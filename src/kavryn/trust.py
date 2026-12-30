"""Owner approval of the exact config, stored outside the project.

An agent can edit ``kavryn.toml``, so its contents carry no authority until a
person approves that exact version. The record and the signing key live in the
user's config folder. This prevents accidents; it cannot stop a hostile process
running as the same user, which could edit those files too.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from kavryn import quick
from kavryn.config import CONFIG_NAME, Config
from kavryn.matcher import program_name

ENV_TRUST = "KAVRYN_TRUST"


def config_home() -> Path:
    return Path(quick.home())


def fingerprint(config: Config) -> str:
    """Hash the config and every project file its commands name directly."""
    digest = hashlib.sha256(b"kavryn-trust-v1\0" + hashlib.sha256(config.raw).digest())
    for path in named_files(config):
        digest.update(path.encode() + b"\0")
        digest.update(hashlib.sha256((config.root / path).read_bytes()).digest())
    return digest.hexdigest()


def named_files(config: Config) -> list[str]:
    found = set()
    for argv in config.commands():
        for arg in argv:
            try:
                path = (config.root / arg).resolve()
                if path.is_file() and path.is_relative_to(config.root):
                    found.add(path.relative_to(config.root).as_posix())
            except (OSError, ValueError):
                continue
    return sorted(found)


def is_trusted(config: Config) -> bool:
    current = fingerprint(config)
    # CI has no terminal to approve from, so it pins the fingerprint instead.
    if os.environ.get(ENV_TRUST) == current:
        return True
    record = _read().get(_key(config.root))
    return isinstance(record, dict) and record.get("fingerprint") == current


def _hashes(config: Config) -> dict[str, str]:
    return {
        path: hashlib.sha256((config.root / path).read_bytes()).hexdigest()
        for path in named_files(config)
    }


def why_untrusted(config: Config) -> str:
    """Name what changed since the owner's last approval, for the agent and the owner."""
    record = _read().get(_key(config.root))
    if not isinstance(record, dict):
        return (
            f"the project owner has not approved {CONFIG_NAME} yet. They need to review it and run "
            "`kavryn trust` in a terminal"
        )
    before, now = record.get("files"), _hashes(config)
    changed = []
    if record.get("config_sha256") != hashlib.sha256(config.raw).hexdigest():
        changed.append(CONFIG_NAME)
    if isinstance(before, dict):
        changed += sorted(p for p in {*before, *now} if before.get(p) != now.get(p))
    names = ", ".join(changed) or f"{CONFIG_NAME} or a file that it names"
    return (
        f"changed since the project owner approved this action: {names}. The owner needs to review "
        "the change and run `kavryn trust` in a terminal"
    )


def trust(config: Config) -> str:
    current = fingerprint(config)
    records = _read()
    records[_key(config.root)] = {
        "fingerprint": current,
        "trusted_at": datetime.now(UTC).isoformat(timespec="seconds"),
        # Kept so that editing or deleting kavryn.toml does not lift the guard.
        "guards": {name: a.match for name, a in config.actions.items() if a.match},
        # The next two let quick.py clear ordinary commands without this module.
        "config_sha256": hashlib.sha256(config.raw).hexdigest(),
        "files": _hashes(config),
        "programs": sorted(
            {
                "py" if name == "python" else name
                for a in config.actions.values()
                for words in a.match
                if (name := program_name(words[0]))
            }
        ),
    }
    write_private(config_home() / "trust.json", json.dumps(records, indent=2).encode())
    return current


def trusted_guards(start: Path) -> dict[str, tuple[tuple[str, ...], ...]]:
    """The commands guarded by the last approved config at or above ``start``."""
    records = _read()
    if not records:
        return {}
    start = start.resolve()
    for folder in (start, *start.parents):
        record = records.get(_key(folder))
        if isinstance(record, dict) and isinstance(record.get("guards"), dict):
            return {n: tuple(tuple(w) for w in words) for n, words in record["guards"].items()}
    return {}


def forget(root: Path) -> None:
    records = _read()
    if records.pop(_key(root), None) is not None:
        write_private(config_home() / "trust.json", json.dumps(records, indent=2).encode())


def _key(root: Path) -> str:
    return quick.key(str(root))


def _read() -> dict[str, Any]:
    try:
        data = json.loads((config_home() / "trust.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_private(path: Path, content: bytes) -> None:
    """Replace a file atomically with owner-only permissions."""
    import tempfile

    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
