"""Recognise declared actions inside an agent's shell command.

This is a guardrail against mistakes, not a boundary: a script, an alias or an
encoded command can get past it. Kavryn reads shell text here only to block it,
and never executes any of it. Standard library only; hooks import this module.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterator
from dataclasses import dataclass

Guards = dict[str, tuple[tuple[str, ...], ...]]

HUMAN_ONLY = {"trust", "approve", "drill", "uninstall"}
_OPERATORS = set(";&|()<>\n")
_ENV_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
_HEREDOC = re.compile(
    r"^(.*?)<<-?[ \t]*(['\"]?)(\w+)\2(.*?)\n(?:(.*?)\n)?[ \t]*\3[ \t]*$", re.S | re.M
)
_PYTHON = re.compile(r"(?:python|py)[0-9.]*")
_SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish"}
_POWERSHELLS = {"powershell", "pwsh"}
_KEYWORDS = {"then", "do", "else", "elif", "if", "while", "until", "!", "{", "time"}
_WRAPPERS = {
    "sudo", "doas", "env", "nohup", "nice", "command", "exec", "builtin", "xargs", "timeout",
    "stdbuf", "winpty", "npx", "bunx", "uvx", "pipx", "start-process", "start", "saps", "call",
}  # fmt: skip
_RUNNER_WRAPPERS = {
    "uv": ("run",),
    "poetry": ("run",),
    "pipenv": ("run",),
    "pdm": ("run",),
    "hatch": ("run",),
    "rye": ("run",),
    "pnpm": ("exec", "dlx"),
    "yarn": ("exec", "dlx", "run"),
    "npm": ("exec",),
    "bundle": ("exec",),
}


@dataclass(frozen=True)
class Match:
    """``action`` is None when the finding is about Kavryn itself."""

    kind: str
    action: str | None = None
    words: tuple[str, ...] = ()


def find(command: str, guards: Guards, *, powershell: bool = False) -> Match | None:
    """Return the first reason to block ``command``, or None to let it pass."""
    if "KAVRYN_TRUST" in command or "KAVRYN_HOME" in command:
        return Match("override")
    return _find(command, guards, powershell, 0)


def _find(command: str, guards: Guards, powershell: bool, depth: int) -> Match | None:
    if depth > 4:
        return None
    try:
        segments = list(_segments(command, powershell))
    except ValueError:
        lowered = command.lower()
        for action, patterns in guards.items():
            for pattern in patterns:
                if re.search(rf"(?<![\w-]){re.escape(program_name(pattern[0]))}(?![\w-])", lowered):
                    return Match("unparseable", action)
        return None
    for words in segments:
        joined = " ".join(words)
        if "$(" in joined or "`" in joined:
            inner = _find(re.sub(r"\$\(|`|\)", ";", joined), guards, powershell, depth + 1)
            if inner:
                return inner
        for candidate in _unwrapped(words):
            found = _check(candidate, guards, powershell, depth)
            if found:
                return found
    return None


def _check(words: list[str], guards: Guards, powershell: bool, depth: int) -> Match | None:
    program = program_name(words[0])
    if program == "kavryn":
        rest = [w for w in words[1:] if not w.startswith("-")]
        if rest and rest[0] in HUMAN_ONLY and "--print" not in words:
            return Match("human_only", words=tuple(words[:3]))
        if rest and rest[0] == "recover" and "--mark-resolved" in words:
            return Match("human_only", words=("kavryn", "recover", "--mark-resolved"))
        return None
    for action, patterns in guards.items():
        if any(_matches(words, pattern) for pattern in patterns):
            return Match("action", action, tuple(words))
    script = _nested(program, words)
    if script is not None:
        return _find(script, guards, program in _POWERSHELLS or powershell, depth + 1)
    return None


def program_name(word: str) -> str:
    """Normalise ``.venv\\Scripts\\Python3.exe`` and similar to ``python``."""
    name = re.split(r"[\\/]", word)[-1].lower()
    name = re.sub(r"\.(exe|cmd|bat|ps1)$", "", name)
    return "python" if _PYTHON.fullmatch(name) else name


def _matches(words: list[str], pattern: tuple[str, ...]) -> bool:
    """Leading words must appear in order; options between them are skipped."""
    if program_name(words[0]) != program_name(pattern[0]):
        return False
    wanted = 1
    after_option = False
    for word in words[1:]:
        if wanted == len(pattern):
            return True
        if _same(word, pattern[wanted]):
            wanted += 1
            after_option = False
        elif word.startswith("-"):
            after_option = "=" not in word
        elif after_option:
            after_option = False
        else:
            return False
    return wanted == len(pattern)


def _same(word: str, wanted: str) -> bool:
    return word.replace("\\", "/").removeprefix("./") == wanted.replace("\\", "/").removeprefix(
        "./"
    )


def _unwrapped(words: list[str]) -> Iterator[list[str]]:
    """Yield the command itself, then what it wraps (``sudo``, ``uv run``, ...)."""
    pending, seen = [words], 0
    while pending and seen < 40:
        seen += 1
        words = pending.pop(0)
        while words and (
            _ENV_ASSIGNMENT.match(words[0]) or words[0] in _KEYWORDS or words[0].startswith("$env:")
        ):
            words = words[1:]
        if not words:
            continue
        yield words
        program = program_name(words[0])
        rest = words[1:]
        if program == "python":
            if "-m" in rest:
                pending.append(rest[rest.index("-m") + 1 :])
            continue
        subcommands = _RUNNER_WRAPPERS.get(program)
        if subcommands is not None:
            index = next((i for i, w in enumerate(rest) if w in subcommands), None)
            if index is None:
                continue
            rest = rest[index + 1 :]
        elif program not in _WRAPPERS:
            continue
        # An option may or may not take a value, so consider both readings.
        for index, word in enumerate(rest[:12]):
            if word.startswith("-"):
                continue
            pending.append(rest[index:])
            previous_is_option = index > 0 and rest[index - 1].startswith("-")
            if not (previous_is_option or _ENV_ASSIGNMENT.match(word) or program == "timeout"):
                break


def _nested(program: str, words: list[str]) -> str | None:
    """Return the script text passed to a shell, if any."""
    rest = words[1:]
    if program in _SHELLS:
        for index, word in enumerate(rest):
            if re.fullmatch(r"-[a-z]*c", word):
                return rest[index + 1] if index + 1 < len(rest) else None
    elif program in _POWERSHELLS:
        for index, word in enumerate(rest):
            if word.lower() in ("-command", "-c"):
                return " ".join(rest[index + 1 :])
    elif program == "cmd":
        for index, word in enumerate(rest):
            if word.lower() in ("/c", "/k", "//c"):
                return " ".join(rest[index + 1 :])
    elif program in ("eval", "invoke-expression", "iex"):
        return " ".join(rest)
    elif program == "wsl":
        return " ".join(w for w in rest if not w.startswith("-"))
    return None


def _segments(command: str, powershell: bool) -> Iterator[list[str]]:
    command = _HEREDOC.sub(_heredoc, command.replace("\r\n", "\n"))
    continuation = "`\n" if powershell else "\\\n"
    lexer = shlex.shlex(
        command.replace(continuation, " "), posix=True, punctuation_chars=";&|()<>\n"
    )
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    if powershell:
        lexer.escape = "`"
    words: list[str] = []
    for token in lexer:
        if token and set(token) <= _OPERATORS:
            if words:
                yield words
            words = []
        elif token:
            words.append(token)
    if words:
        yield words


def _heredoc(match: re.Match[str]) -> str:
    """Drop here-document text, which is data, unless a shell will execute it."""
    head, body = match[1], match[5] or ""
    line = head.rsplit("\n", 1)[-1]
    executed = any(program_name(word) in _SHELLS for word in re.split(r"[\s|;&]+", line) if word)
    return f"{head}{match[4]}\n{body if executed else ''}\n"
