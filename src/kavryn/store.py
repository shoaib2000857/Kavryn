"""The project's run history, target locks and approvals.

Each stage is written before it starts, so a killed process leaves a row that
blocks its target until somebody recovers it.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import os
import secrets
import sqlite3
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from kavryn.errors import BlockedError, KavrynError

STATE_DIR = ".kavryn"
APPROVAL_SECONDS = 15 * 60

# A run in one of these stages has touched, or may have touched, its target.
RISKY_STAGES = ("running", "checking", "undoing", "undo_checking")
_OPEN = "(result = 'needs_attention' OR (result IS NULL AND stage NOT IN ('waiting', 'approved')))"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    source TEXT NOT NULL,
    params TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    stage TEXT NOT NULL,
    result TEXT,
    reason TEXT NOT NULL DEFAULT '',
    resolved_by TEXT,
    child_pid INTEGER,
    created REAL NOT NULL,
    updated REAL NOT NULL,
    detail TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS runs_target ON runs (target, resolved_by);
"""


@dataclass(frozen=True)
class Run:
    id: str
    action: str
    target: str
    source: str
    params: dict[str, str]
    fingerprint: str
    stage: str
    result: str | None
    reason: str
    resolved_by: str | None
    child_pid: int | None
    created: float
    updated: float
    detail: dict[str, Any]

    @property
    def unresolved(self) -> bool:
        if self.resolved_by is not None or self.stage in ("waiting", "approved"):
            return False
        return self.result is None or self.result == "needs_attention"


class Store:
    def __init__(self, root: Path) -> None:
        self.folder = root / STATE_DIR
        self.folder.mkdir(exist_ok=True)
        ignore = self.folder / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")
        self._db = sqlite3.connect(self.folder / "runs.sqlite3", timeout=15, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript(_SCHEMA)
        self._locks: dict[str, IO[bytes]] = {}

    @staticmethod
    def exists(root: Path) -> bool:
        return (root / STATE_DIR / "runs.sqlite3").is_file()

    def close(self) -> None:
        self._db.close()
        for name in list(self._locks):
            self.release(name)

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def run_folder(self, run_id: str) -> Path:
        folder = self.folder / "runs" / run_id
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    # Runs

    def begin(
        self,
        *,
        action: str,
        target: str,
        source: str,
        params: dict[str, str],
        fingerprint: str,
        needs_approval: bool,
    ) -> tuple[Run, bool]:
        """Claim the target. Returns the run and whether it may proceed.

        Raises ``BlockedError`` while the target has an unresolved run.
        """
        now = time.time()
        encoded = json.dumps(params, sort_keys=True)
        with self._transaction():
            row = self._db.execute(
                f"SELECT * FROM runs WHERE target = ? AND resolved_by IS NULL AND {_OPEN} LIMIT 1",
                (target,),
            ).fetchone()
            if row is not None:
                other = _run(row)
                if self.is_active(other):
                    raise BlockedError(f"run {other.id} is still working on {target}")
                raise BlockedError(
                    f"{target} has an unresolved run, {other.id}. "
                    f"See `kavryn show {other.id}`, then use `kavryn recover {other.id} --undo`"
                )
            if needs_approval:
                row = self._db.execute(
                    "SELECT * FROM runs WHERE action = ? AND target = ? AND source = ? "
                    "AND params = ? AND fingerprint = ? AND stage IN ('waiting', 'approved') "
                    "AND result IS NULL AND created > ? ORDER BY created DESC LIMIT 1",
                    (action, target, source, encoded, fingerprint, now - APPROVAL_SECONDS),
                ).fetchone()
                if row is not None:
                    found = _run(row)
                    if found.stage == "waiting":
                        return found, False
                    # Moving the approved row forward makes the approval single-use.
                    self._lock(found.id)
                    self._db.execute(
                        "UPDATE runs SET stage = 'capturing', updated = ? WHERE id = ?",
                        (now, found.id),
                    )
                    return self.get(found.id), True
            run_id = f"k-{secrets.token_hex(4)}"
            stage = "waiting" if needs_approval else "capturing"
            if not needs_approval:
                self._lock(run_id)
            self._db.execute(
                "INSERT INTO runs (id, action, target, source, params, fingerprint, stage, "
                "created, updated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, action, target, source, encoded, fingerprint, stage, now, now),
            )
        return self.get(run_id), not needs_approval

    def approve(self, run_id: str, by: str) -> Run:
        now = time.time()
        with self._transaction():
            run = self.get(run_id)
            if run.stage != "waiting":
                raise KavrynError(f"{run.id} is not waiting for approval")
            if run.created <= now - APPROVAL_SECONDS:
                raise KavrynError(f"{run.id} expired. Ask the agent to run the action again")
            self._update(run_id, stage="approved", detail={"approved_by": by, "approved_at": now})
        return self.get(run_id)

    def stage(self, run_id: str, stage: str) -> None:
        self._update(run_id, stage=stage)

    def child(self, run_id: str, pid: int | None) -> None:
        self._update(run_id, child_pid=pid)

    def finish(self, run_id: str, result: str, reason: str, detail: dict[str, Any]) -> None:
        self._update(run_id, stage="done", result=result, reason=reason, detail=detail)

    def resolve(self, run_id: str, by: str) -> None:
        self._update(run_id, resolved_by=by)

    def record_blocked(self, *, action: str, target: str, source: str, reason: str) -> Run:
        now = time.time()
        run_id = f"k-{secrets.token_hex(4)}"
        self._db.execute(
            "INSERT INTO runs (id, action, target, source, params, fingerprint, stage, result, "
            "reason, created, updated) VALUES (?, ?, ?, ?, '{}', '', 'done', 'blocked', ?, ?, ?)",
            (run_id, action, target, source, reason, now, now),
        )
        return self.get(run_id)

    def get(self, run_id: str) -> Run:
        rows = self._db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchall()
        if not rows:
            raise KavrynError(f"no run called {run_id}. `kavryn status` lists them")
        return _run(rows[0])

    def recent(self, limit: int = 20) -> list[Run]:
        rows = self._db.execute(
            "SELECT * FROM runs ORDER BY created DESC, rowid DESC LIMIT ?", (limit,)
        )
        return [_run(row) for row in rows]

    def undone_since(self, action: str, since: float) -> list[Run]:
        """Runs of ``action`` that were undone since it last worked, newest first."""
        rows = self._db.execute(
            "SELECT * FROM runs WHERE action = ? AND source = 'config' AND created >= ? "
            "AND result IN ('undone', 'verified') ORDER BY created DESC, rowid DESC",
            (action, since),
        )
        runs = itertools.takewhile(lambda run: run.result == "undone", map(_run, rows))
        return [run for run in runs if not run.detail.get("drill")]

    def unresolved(self) -> list[Run]:
        rows = self._db.execute(
            f"SELECT * FROM runs WHERE resolved_by IS NULL AND {_OPEN} ORDER BY created"
        )
        return [_run(row) for row in rows]

    # Liveness: the operating system drops the lock when a process dies.

    def is_active(self, run: Run) -> bool:
        """Whether the Kavryn process performing this run is still alive."""
        if run.result is not None:
            return False
        if run.id in self._locks:
            return True
        try:
            stream = self._lock_path(run.id).open("ab")
        except OSError:
            return False
        with stream:
            if not _try_lock(stream):
                return True
            _unlock(stream)
        return False

    def claim(self, run_id: str) -> None:
        """Take over a dead run for recovery."""
        self._lock(run_id)

    def release(self, run_id: str) -> None:
        stream = self._locks.pop(run_id, None)
        if stream is not None:
            _unlock(stream)
            stream.close()
            with contextlib.suppress(OSError):
                self._lock_path(run_id).unlink()

    def _lock(self, run_id: str) -> None:
        path = self._lock_path(run_id)
        path.parent.mkdir(exist_ok=True)
        stream = path.open("ab")
        if not _try_lock(stream):
            stream.close()
            raise BlockedError(f"run {run_id} is still active")
        self._locks[run_id] = stream

    def _lock_path(self, run_id: str) -> Path:
        return self.folder / "locks" / run_id

    def _update(self, run_id: str, **values: Any) -> None:
        if "detail" in values:
            merged = {**self.get(run_id).detail, **values["detail"]}
            values["detail"] = json.dumps(merged)
        values["updated"] = time.time()
        columns = ", ".join(f"{name} = ?" for name in values)
        self._db.execute(f"UPDATE runs SET {columns} WHERE id = ?", (*values.values(), run_id))

    @contextlib.contextmanager
    def _transaction(self) -> Iterator[None]:
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")


def _run(row: sqlite3.Row) -> Run:
    values = dict(row)
    values["params"] = json.loads(values["params"])
    values["detail"] = json.loads(values["detail"])
    return Run(**values)


if sys.platform == "win32":
    import msvcrt

    def _try_lock(stream: IO[bytes]) -> bool:
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(stream: IO[bytes]) -> None:
        stream.seek(0)
        with contextlib.suppress(OSError):
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(stream: IO[bytes]) -> bool:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(stream: IO[bytes]) -> None:
        fcntl.flock(stream, fcntl.LOCK_UN)


def local_user() -> str:
    for name in ("USERNAME", "USER", "LOGNAME"):
        if value := os.environ.get(name):
            return "".join(c if c.isalnum() or c in "._-" else "_" for c in value)[:60]
    return "local"
