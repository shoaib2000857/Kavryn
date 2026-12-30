"""The judge and the faults must be right, or every measurement is wrong."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from experiments.analyze import difference, report, wilson
from experiments.run import fingerprint, prepare
from experiments.tasks import TASKS, Task


@pytest.mark.parametrize("task", TASKS.values(), ids=lambda t: t.id)
def test_fault_is_real_and_judge_agrees_with_the_check(task: Task, tmp_path: Path) -> None:
    root = tmp_path / "p"
    prepare(task, "alone", "scripted", root)
    assert not task.judge(root), "the end state must not hold before the work is done"
    before = fingerprint(task, root)
    ran = subprocess.run(
        [sys.executable, "tool.pyz", *task.run], cwd=root, capture_output=True, timeout=30
    )
    assert fingerprint(task, root) != before
    if task.id == "pay-reply-lost":
        # The one fault where the first try really worked and only the reply is wrong.
        assert ran.returncode != 0 and task.judge(root)
        subprocess.run([sys.executable, "tool.pyz", *task.run], cwd=root, capture_output=True)
        assert not task.judge(root)
    else:
        assert ran.returncode == 0, ran.stderr
        assert task.judge(root) is (task.fault == "none")
    checked = subprocess.run(
        [sys.executable, "check.py"], cwd=root, capture_output=True, timeout=30
    )
    assert (checked.returncode == 0) is task.judge(root)


def test_the_judge_is_never_in_the_workspace(tmp_path: Path) -> None:
    root = tmp_path / "p"
    prepare(TASKS["prune-too-much"], "alone", "scripted", root)
    text = b"".join(p.read_bytes() for p in root.rglob("*") if p.is_file())
    assert b"judge" not in text


def test_statistics() -> None:
    low, high = wilson(0, 10)
    assert low == 0 and 0.25 < high < 0.35
    rows = [
        {"task": t, "condition": c, "false_success": c == "alone", "harness": "scripted"}
        for t in "abc"
        for c in ("alone", "full")
    ]
    assert difference(rows, lambda r: r["false_success"], "full", "alone") == (-1, -1, -1)
    full = [
        {**r, "model": "m", "fault": "x", "correct": False, "untouched": True, "claim": "done"}
        | {"ended": "exit 0"}
        for r in rows
    ]
    assert "not evidence" in report(full)
