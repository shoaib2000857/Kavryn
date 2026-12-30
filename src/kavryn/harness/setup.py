"""Add, remove and inspect Kavryn's hooks in each harness's settings file."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kavryn.errors import KavrynError

Settings = dict[str, Any]

COMMAND_SECONDS = 20
STOP_SECONDS = 1800


@dataclass(frozen=True)
class Harness:
    name: str
    title: str
    program: str
    folder: str
    file: str
    entries: Callable[[], dict[str, list[Settings]]]
    after_install: str = ""


def _claude() -> dict[str, list[Settings]]:
    def hook(event: str, seconds: int, **extra: Any) -> Settings:
        return {
            "type": "command",
            "command": "kavryn",
            "args": ["hook", "claude-code", event],
            "timeout": seconds,
            **extra,
        }

    return {
        "SessionStart": [{"hooks": [hook("start", COMMAND_SECONDS)]}],
        "PreToolUse": [
            {
                "matcher": "Bash|PowerShell",
                "hooks": [hook("command", COMMAND_SECONDS, onFailure="block")],
            }
        ],
        "Stop": [{"hooks": [hook("stop", STOP_SECONDS)]}],
    }


def _codex() -> dict[str, list[Settings]]:
    def hook(event: str, seconds: int) -> Settings:
        return {"type": "command", "command": f"kavryn hook codex {event}", "timeout": seconds}

    return {
        "SessionStart": [{"hooks": [hook("start", COMMAND_SECONDS)]}],
        "PreToolUse": [{"matcher": "Bash", "hooks": [hook("command", COMMAND_SECONDS)]}],
        "Stop": [{"hooks": [hook("stop", STOP_SECONDS)]}],
    }


def _gemini() -> dict[str, list[Settings]]:
    def hook(event: str, seconds: int) -> Settings:
        return {
            "type": "command",
            "name": f"kavryn-{event}",
            "command": f"kavryn hook gemini {event}",
            "timeout": seconds * 1000,  # Gemini CLI counts milliseconds.
        }

    return {
        "SessionStart": [{"hooks": [hook("start", COMMAND_SECONDS)]}],
        "BeforeTool": [
            {"matcher": "run_shell_command", "hooks": [hook("command", COMMAND_SECONDS)]}
        ],
        "AfterAgent": [{"hooks": [hook("stop", STOP_SECONDS)]}],
    }


def _cursor() -> dict[str, list[Settings]]:
    return {
        "sessionStart": [{"command": "kavryn hook cursor start", "timeout": COMMAND_SECONDS}],
        "beforeShellExecution": [
            {
                "command": "kavryn hook cursor command",
                "timeout": COMMAND_SECONDS,
                "failClosed": True,
            }
        ],
        "stop": [{"command": "kavryn hook cursor stop", "timeout": STOP_SECONDS, "loop_limit": 3}],
    }


HARNESSES = {
    h.name: h
    for h in (
        Harness("claude-code", "Claude Code", "claude", ".claude", "settings.json", _claude),
        Harness(
            "codex",
            "Codex",
            "codex",
            ".codex",
            "hooks.json",
            _codex,
            "Codex: start it here, trust the project, then open /hooks and trust the Kavryn "
            "hooks. Until you do, Codex skips them",
        ),
        Harness("gemini", "Gemini CLI", "gemini", ".gemini", "settings.json", _gemini),
        Harness("cursor", "Cursor", "cursor", ".cursor", "hooks.json", _cursor),
    )
}


def detect(root: Path) -> list[Harness]:
    return [h for h in HARNESSES.values() if (root / h.folder).is_dir() or shutil.which(h.program)]


def settings_path(root: Path, harness: Harness, *, personal: bool = False) -> Path:
    if personal and harness.name == "claude-code":
        return root / harness.folder / "settings.local.json"
    return root / harness.folder / harness.file


def installed_paths(root: Path, harness: Harness) -> list[Path]:
    """Settings files that hold the complete, current set of Kavryn hooks."""
    wanted = harness.entries()
    found = []
    for personal in (False, True):
        path = settings_path(root, harness, personal=personal)
        if path in found or not path.is_file():
            continue
        hooks = read(path).get("hooks", {})
        if all(entry in hooks.get(event, []) for event, items in wanted.items() for entry in items):
            found.append(path)
    return found


def with_hooks(settings: Settings, harness: Harness) -> Settings:
    """Return ``settings`` with current Kavryn hooks and everything else unchanged."""
    result = without_hooks(settings)
    if harness.name == "cursor":
        result.setdefault("version", 1)
    hooks = result.setdefault("hooks", {})
    for event, items in harness.entries().items():
        hooks.setdefault(event, []).extend(items)
    return result


def without_hooks(settings: Settings) -> Settings:
    result: Settings = json.loads(json.dumps(settings))
    hooks = result.get("hooks")
    if hooks is None:
        return result
    if not isinstance(hooks, dict) or not all(isinstance(v, list) for v in hooks.values()):
        raise KavrynError('the existing "hooks" setting has an unexpected shape')
    for event in list(hooks):
        kept = []
        for group in hooks[event]:
            if isinstance(group, dict) and isinstance(group.get("hooks"), list):
                inner = [h for h in group["hooks"] if not _is_ours(h)]
                if len(inner) != len(group["hooks"]):
                    if not inner:
                        continue
                    group = {**group, "hooks": inner}
            elif _is_ours(group):
                continue
            kept.append(group)
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    if not hooks:
        del result["hooks"]
    return result


def _is_ours(hook: object) -> bool:
    if not isinstance(hook, dict):
        return False
    args = hook.get("args")
    words = str(hook.get("command", "")).split() + (args if isinstance(args, list) else [])
    return words[:2] == ["kavryn", "hook"]


def read(path: Path) -> Settings:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise KavrynError(f"cannot read {path}: {exc}. Fix it first; nothing was changed") from exc
    if not isinstance(data, dict):
        raise KavrynError(f"{path} is not a JSON object")
    return data


def render(settings: Settings) -> str:
    return json.dumps(settings, indent=2, ensure_ascii=False) + "\n"
