"""Run declared commands with real limits and no shell."""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Literal

OUTPUT_LIMIT = 1024 * 1024
# cmd.exe re-parses arguments passed to batch files, so quoting cannot protect these.
_BATCH_UNSAFE = set('&|<>^"%!\r\n')

# Set by the command line on Ctrl-C or SIGTERM. Raising from a signal handler
# could skip the undo, so running commands poll this flag instead.
interrupted = threading.Event()

Status = Literal["exited", "timeout", "interrupted", "not_started"]


@dataclass(frozen=True)
class ProcessResult:
    status: Status
    exit_code: int | None
    seconds: float
    output: bytes
    output_sha256: str
    truncated: bool
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "exited" and self.exit_code == 0

    def describe(self) -> str:
        if self.status == "exited":
            return f"exit {self.exit_code}"
        if self.status == "timeout":
            return f"stopped after {self.seconds:.0f}s time limit"
        if self.status == "interrupted":
            return "interrupted"
        return f"could not start: {self.error}"


def run(
    argv: tuple[str, ...],
    *,
    cwd: Path,
    timeout: float,
    env: dict[str, str] | None = None,
    untrusted: frozenset[str] = frozenset(),
    on_start: Callable[[int], None] | None = None,
    interruptible: bool = True,
) -> ProcessResult:
    """Run one command, ending its whole process tree at the time limit.

    ``untrusted`` names argument values that came from the agent.
    """
    started = time.monotonic()

    def failed(message: str) -> ProcessResult:
        empty = hashlib.sha256(b"").hexdigest()
        return ProcessResult(
            "not_started", None, time.monotonic() - started, b"", empty, False, message
        )

    program = resolve_program(argv[0], cwd)
    if program is None:
        return failed(f"{argv[0]} was not found")
    if program.lower().endswith((".cmd", ".bat")) and any(
        set(value) & _BATCH_UNSAFE for value in untrusted
    ):
        return failed("a parameter contains characters that are unsafe for a Windows batch file")
    options: dict[str, object] = {}
    if sys.platform == "win32":
        options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True
    try:
        process = subprocess.Popen(
            [program, *argv[1:]],
            cwd=cwd,
            env={**os.environ, **(env or {})},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            **options,  # type: ignore[call-overload]
        )
    except OSError as exc:
        return failed(exc.strerror or type(exc).__name__)
    if on_start is not None:
        on_start(process.pid)
    collector = _Collector(process.stdout)
    status: Status = "exited"
    while True:
        remaining = timeout - (time.monotonic() - started)
        try:
            process.wait(timeout=max(0.0, min(0.1, remaining)))
            break
        except subprocess.TimeoutExpired:
            if interruptible and interrupted.is_set():
                status = "interrupted"
                break
            if remaining <= 0:
                status = "timeout"
                break
    if status != "exited":
        kill_tree(process.pid)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=10)
    # A background grandchild can hold the pipe open; never wait on it for long.
    collector.join(2)
    return ProcessResult(
        status,
        process.returncode,
        time.monotonic() - started,
        bytes(collector.kept),
        collector.digest.hexdigest(),
        collector.truncated,
    )


def kill_tree(pid: int) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            capture_output=True,
            timeout=15,
            check=False,
        )
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGKILL)


def is_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel.CloseHandle(handle)
        return code.value == 259
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def resolve_program(program: str, cwd: Path) -> str | None:
    if "/" in program or "\\" in program:
        path = Path(program)
        return shutil.which(str(path if path.is_absolute() else cwd / path))
    return shutil.which(program)


class _Collector:
    """Drain output so the child never blocks, keeping only the first part."""

    def __init__(self, stream: IO[bytes] | None) -> None:
        self.kept = bytearray()
        self.truncated = False
        self.digest = hashlib.sha256()
        self._stream = stream
        self._thread = threading.Thread(target=self._drain, daemon=True)
        self._thread.start()

    def _drain(self) -> None:
        if self._stream is None:
            return
        with contextlib.suppress(OSError, ValueError):
            while chunk := os.read(self._stream.fileno(), 65536):
                self.digest.update(chunk)
                room = OUTPUT_LIMIT - len(self.kept)
                self.kept += chunk[:room]
                self.truncated |= len(chunk) > room

    def join(self, seconds: float) -> None:
        self._thread.join(seconds)
        if not self._thread.is_alive() and self._stream is not None:
            self._stream.close()
