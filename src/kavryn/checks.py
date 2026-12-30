"""Run independent checks. A check that cannot run never counts as passed."""

from __future__ import annotations

import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from kavryn import proc
from kavryn.config import Check, fill

CheckStatus = Literal["passed", "failed", "could_not_run"]
_RETRY_SECONDS = 0.5
_BODY_LIMIT = 1024 * 1024


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: CheckStatus
    detail: str
    seconds: float = 0.0
    output_sha256: str | None = None
    output: bytes = b""

    @property
    def passed(self) -> bool:
        return self.status == "passed"


def run_check(
    check: Check,
    *,
    root: Path,
    params: dict[str, str],
    env: dict[str, str],
    interruptible: bool = True,
) -> CheckResult:
    """Run one check, retrying a failure until its ``within`` period ends."""
    started = time.monotonic()
    while True:
        result = (
            _http(check)
            if check.http is not None
            else _command(check, root, params, env, interruptible)
        )
        elapsed = time.monotonic() - started
        stopping = interruptible and proc.interrupted.is_set()
        if result.passed or stopping or elapsed + _RETRY_SECONDS >= check.within:
            detail = result.detail
            if not result.passed and check.within:
                detail += f", for {elapsed:.0f}s"
            return CheckResult(
                check.name, result.status, detail, elapsed, result.output_sha256, result.output
            )
        time.sleep(_RETRY_SECONDS)


def _command(
    check: Check, root: Path, params: dict[str, str], env: dict[str, str], interruptible: bool
) -> CheckResult:
    assert check.command is not None
    result = proc.run(
        fill(check.command, params),
        cwd=root,
        timeout=check.timeout,
        env=env,
        untrusted=frozenset(params.values()),
        interruptible=interruptible,
    )
    status: CheckStatus = (
        "passed" if result.ok else "failed" if result.status == "exited" else "could_not_run"
    )
    return CheckResult(
        check.name, status, result.describe(), 0, result.output_sha256, result.output
    )


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: object, **_kwargs: object) -> None:
        return None


def _http(check: Check) -> CheckResult:
    assert check.http is not None
    handlers: list[urllib.request.BaseHandler] = [_NoRedirects()]
    host = urllib.parse.urlparse(check.http).hostname
    if host in ("localhost", "127.0.0.1", "::1"):
        handlers.append(urllib.request.ProxyHandler({}))
    opener = urllib.request.build_opener(*handlers)
    request = urllib.request.Request(check.http, headers={"User-Agent": "kavryn"})
    try:
        with opener.open(request, timeout=check.timeout) as response:
            status, body = response.status, response.read(_BODY_LIMIT)
    except urllib.error.HTTPError as exc:
        with exc:
            status, body = exc.code, exc.read(_BODY_LIMIT)
    except (OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        return CheckResult(check.name, "could_not_run", f"no answer: {reason}"[:300])
    if status != check.expect:
        return CheckResult(check.name, "failed", f"got {status}, expected {check.expect}")
    if check.contains is not None and check.contains.encode() not in body:
        return CheckResult(check.name, "failed", "the expected text was missing")
    return CheckResult(check.name, "passed", f"got {status}")
