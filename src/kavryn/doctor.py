"""Test the setup by exercising it, rather than by reading settings files alone."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from kavryn import proc, trust
from kavryn.config import CONFIG_NAME, Config, find_root, load
from kavryn.errors import KavrynError
from kavryn.guard import last_started
from kavryn.harness import setup


@dataclass(frozen=True)
class Finding:
    status: str  # ok, warn or fail
    text: str


def examine(cwd: Path) -> list[Finding]:
    root = find_root(cwd)
    if root is None:
        return [Finding("fail", f"no {CONFIG_NAME} here or above. Run `kavryn init`")]
    found: list[Finding] = []
    program = shutil.which("kavryn")
    if program is None:
        found.append(Finding("fail", "`kavryn` is not on PATH, so hooks cannot start it"))
    else:
        found.append(Finding("ok", f"kavryn is on PATH ({program})"))
    try:
        config = load(root)
    except KavrynError as exc:
        return [*found, Finding("fail", str(exc))]
    count = len(config.actions)
    found.append(Finding("ok", f"{CONFIG_NAME} is valid ({count} action{'s' * (count != 1)})"))
    if trust.is_trusted(config):
        found.append(Finding("ok", "this version of the config is trusted"))
    else:
        found.append(
            Finding("fail", "this version of the config is not trusted. Run `kavryn trust`")
        )
    found += _programs(config)
    for harness in setup.detect(root):
        found += _harness(root, config, harness, program)
    return found


def _programs(config: Config) -> list[Finding]:
    missing = sorted(
        {c[0] for c in config.commands() if proc.resolve_program(c[0], config.root) is None}
    )
    return [
        Finding("fail", f"{name} is used in {CONFIG_NAME} but was not found") for name in missing
    ]


def _harness(
    root: Path, config: Config, harness: setup.Harness, program: str | None
) -> list[Finding]:
    try:
        paths = setup.installed_paths(root, harness)
    except KavrynError as exc:
        return [Finding("fail", str(exc))]
    if not paths:
        return [Finding("warn", f"{harness.title}: hooks are not installed. Run `kavryn init`")]
    found = [Finding("ok", f"{harness.title}: hooks installed in {paths[0].relative_to(root)}")]
    pattern = next((a.match[0] for a in config.actions.values() if a.match), None)
    if program and pattern:
        found.append(_simulate(root, harness, program, " ".join(pattern)))
    seen = last_started(root, harness.name)
    changed = paths[0].stat().st_mtime
    if seen is None or seen < changed:
        found.append(
            Finding(
                "warn",
                f"{harness.title}: its hooks have not run since they were installed. "
                f"{harness.after_install or 'Start a new session here, then run this again'}",
            )
        )
    else:
        found.append(Finding("ok", f"{harness.title}: a real session has run the hooks"))
    return found


def _simulate(root: Path, harness: setup.Harness, program: str, command: str) -> Finding:
    """Send the installed program a real-shaped call that must be blocked."""
    payload = {
        "session_id": "kavryn-doctor",
        "cwd": str(root),
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "command": command,
    }
    started = time.monotonic()
    try:
        result = subprocess.run(
            [program, "hook", harness.name, "command"],
            input=json.dumps(payload).encode(),
            capture_output=True,
            cwd=root,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Finding("fail", f"{harness.title}: the hook could not run ({exc})")
    took = (time.monotonic() - started) * 1000
    if b'"deny"' not in result.stdout:
        return Finding("fail", f"{harness.title}: the hook did not block `{command}`")
    return Finding("ok", f"{harness.title}: `{command}` is blocked and redirected ({took:.0f} ms)")
