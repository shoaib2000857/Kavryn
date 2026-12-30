"""Built-in capture and restore for project files."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path

from kavryn.errors import BlockedError

SIZE_LIMIT = 500 * 1024 * 1024
Manifest = dict[str, str]


def scan(root: Path, patterns: tuple[str, ...]) -> Manifest:
    """Map each matching project file to the hash of its contents."""
    found: Manifest = {}
    total = 0
    for pattern in patterns:
        matches = [root / pattern] if (root / pattern).exists() else list(root.glob(pattern))
        for match in matches:
            for path in sorted(match.rglob("*")) if match.is_dir() else [match]:
                relative = path.relative_to(root)
                if relative.parts[0] in (".git", ".kavryn"):
                    continue
                if path.is_symlink():
                    raise BlockedError(f"file capture does not support links: {relative}")
                if not path.is_file():
                    continue
                if not path.resolve().is_relative_to(root):
                    raise BlockedError(f"{relative} is outside the project")
                if relative.as_posix() in found:
                    continue
                total += path.stat().st_size
                if total > SIZE_LIMIT:
                    raise BlockedError("the captured files are larger than 500 MB")
                found[relative.as_posix()] = _hash(path)
    return found


def save(root: Path, patterns: tuple[str, ...], store: Path) -> Manifest:
    manifest = scan(root, patterns)
    for name, digest in manifest.items():
        copy = store / "files" / digest
        if not copy.exists():
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / name, copy)
        if _hash(copy) != digest:
            raise BlockedError(f"{name} changed while it was being saved")
    write_manifest(store / "before.json", manifest)
    return manifest


def conflicts(root: Path, patterns: tuple[str, ...], store: Path) -> list[str]:
    """Files changed by something else since the action finished."""
    after = read_manifest(store / "after.json")
    if after is None:
        return []
    now = scan(root, patterns)
    return sorted(name for name in {*after, *now} if after.get(name) != now.get(name))


def restore(root: Path, patterns: tuple[str, ...], store: Path) -> None:
    """Put files back, keeping a copy of whatever is replaced or removed."""
    before = read_manifest(store / "before.json")
    if before is None:
        raise OSError("the saved file list is missing")
    now = scan(root, patterns)
    aside = store / "replaced"
    for name, digest in now.items():
        if before.get(name) != digest:
            copy = aside / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / name, copy)
            if name not in before:
                (root / name).unlink()
    for name, digest in before.items():
        if now.get(name) == digest:
            continue
        source = store / "files" / digest
        if _hash(source) != digest:
            raise OSError(f"the saved copy of {name} is damaged")
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.kavryn-restore")
        shutil.copy2(source, temporary)
        os.replace(temporary, target)


def differences(root: Path, patterns: tuple[str, ...], store: Path) -> list[str]:
    """Files that do not match the saved state. Empty means fully restored."""
    before = read_manifest(store / "before.json") or {}
    now = scan(root, patterns)
    return sorted(name for name in {*before, *now} if before.get(name) != now.get(name))


def write_manifest(path: Path, manifest: Manifest) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")


def read_manifest(path: Path) -> Manifest | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
