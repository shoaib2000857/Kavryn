from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from kavryn import proc, trust
from kavryn.config import Config, load
from kavryn.runner import Outcome, run_declared

# A tiny "database": one text file outside Kavryn's own file capture.
TOOL = """
import os, pathlib, sys, time
db = pathlib.Path("db.txt")
saved = pathlib.Path(os.environ.get("KAVRYN_STATE_DIR", ".")) / "dump.txt"
verb, *rest = sys.argv[1:]
if verb == "dump": saved.write_text(db.read_text())
elif verb == "set": db.write_text(rest[0])
elif verb == "copy": db.write_text(pathlib.Path("wanted.txt").read_text())
elif verb == "half": db.write_text("half"); sys.exit(3)
elif verb == "slow": db.write_text("half"); time.sleep(60)
elif verb == "restore": db.write_text(saved.read_text())
elif verb == "compare": sys.exit(db.read_text() != saved.read_text())
elif verb == "is": sys.exit(db.read_text() != rest[0])
elif verb == "fail": print("broken"); sys.exit(1)
"""


class Project:
    def __init__(self, root: Path) -> None:
        self.root = root
        (root / "tool.py").write_text(TOOL, encoding="utf-8")
        (root / "db.txt").write_text("original")

    @property
    def db(self) -> str:
        return (self.root / "db.txt").read_text()

    def write(self, text: str) -> Config:
        text = text.replace("PY", f"'{sys.executable}', 'tool.py'")
        (self.root / "kavryn.toml").write_text("version = 1\n" + text, encoding="utf-8")
        return load(self.root)

    def trusted(self, text: str) -> Config:
        config = self.write(text)
        trust.trust(config)
        return config

    def action(
        self, *, run: str = "'set', 'new'", check: str = "'is', 'new'", more: str = ""
    ) -> str:
        return f"""
[actions.change]
target = "db:test"
match = ["dbtool set"]
capture = [PY, 'dump']
run = [PY, {run}]
undo = [PY, 'restore']
{more}
[[actions.change.check]]
name = "value is right"
command = [PY, {check}]
[[actions.change.undo_check]]
name = "restored"
command = [PY, 'compare']
"""

    def run(self, config: Config, name: str = "change", **params: str) -> Outcome:
        return run_declared(config, name, params)

    def git(self, *args: str) -> None:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(
            ["git", *identity, *args], cwd=self.root, check=True, capture_output=True, timeout=30
        )


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: Any) -> Iterator[None]:
    monkeypatch.setenv("KAVRYN_HOME", str(tmp_path_factory.mktemp("home")))
    for name in ("KAVRYN_TRUST", "CODEX_SANDBOX_NETWORK_DISABLED", "CLAUDE_PROJECT_DIR"):
        monkeypatch.delenv(name, raising=False)
    yield
    proc.interrupted.clear()


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project(tmp_path)
