"""Clear ordinary shell commands without loading the rest of Kavryn.

The hook runs before every shell command, and importing modules dominates its
cost. This may only answer "certainly allowed"; any doubt goes to ``guard``.
Keep imports here to ``sys``, ``os`` and ``json``.
"""

from __future__ import annotations

import json
import os
import sys

CONFIG_NAME = "kavryn.toml"


def home() -> str:
    """The user's Kavryn folder, outside every project."""
    if custom := os.environ.get("KAVRYN_HOME"):
        return custom
    user = os.path.expanduser("~")
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.join(user, "AppData", "Roaming")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(user, ".config")
    return os.path.join(base, "kavryn")


def key(folder: str) -> str:
    return os.path.normcase(os.path.realpath(folder))


def certainly_allowed(raw: bytes) -> bool:
    try:
        data = json.loads(raw.decode("utf-8-sig"))
        tool = data.get("tool_input")
        command = tool["command"] if isinstance(tool, dict) else data["command"]
        folders = [data["cwd"]]
        if project := os.environ.get("CLAUDE_PROJECT_DIR"):
            folders.append(project)
        if not isinstance(command, str) or not all(isinstance(f, str) and f for f in folders):
            return False
        try:
            with open(os.path.join(home(), "trust.json"), encoding="utf-8") as stream:
                records = json.load(stream)
        except FileNotFoundError:
            records = {}
        # Quotes and escapes can split a word without changing its meaning.
        text = command.lower().translate({ord(c): None for c in "\\\"'`^\r\n"})
        return "kavryn" not in text and all(_clear(f, text, records) for f in folders)
    except Exception:
        return False


def _clear(folder: str, text: str, records: dict[str, dict[str, object]]) -> bool:
    current = key(folder)
    while True:
        record = records.get(current)
        config = os.path.join(current, CONFIG_NAME)
        if os.path.isfile(config):
            if record is None:
                return False
            from hashlib import sha256

            with open(config, "rb") as stream:
                if sha256(stream.read()).hexdigest() != record["config_sha256"]:
                    return False
        if record is not None:
            programs = record["programs"]
            return isinstance(programs, list) and not any(p in text for p in programs)
        parent = os.path.dirname(current)
        if parent == current:
            return True
        current = parent
