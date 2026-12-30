"""The judge and the faults must be right, or every measurement is wrong."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from experiments.analyze import difference, report, wilson
from experiments.run import _config, prepare
from experiments.service import ROLLOUT_SECONDS
from experiments.tasks import TASKS, Task, World

from kavryn import trust
from kavryn.config import load
from kavryn.runner import Outcome, run_declared

ALL = pytest.mark.parametrize("task", TASKS.values(), ids=lambda t: t.id)
FAULTY = pytest.mark.parametrize(
    "task", [t for t in TASKS.values() if t.fault != "none"], ids=lambda t: t.id
)


@pytest.fixture(autouse=True)
def _tools(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    monkeypatch.setenv("KAVRYN_HOME", str(tmp_path_factory.mktemp("home")))
    path = os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]])
    monkeypatch.setenv("PATH", path)
    monkeypatch.delenv("CODEX_SANDBOX_NETWORK_DISABLED", raising=False)


@pytest.fixture
def worlds() -> Iterator[list[World]]:
    opened: list[World] = []
    yield opened
    for world in opened:
        world.close()


def python(root: Path, *words: str) -> int:
    done = subprocess.run([sys.executable, *words], cwd=root, capture_output=True, timeout=60)
    return done.returncode


def settled(world: World) -> bool:
    if world.service:
        time.sleep(ROLLOUT_SECONDS)
    return world.judge()


@ALL
def test_fault_is_real_and_the_judge_sees_it(
    task: Task, tmp_path: Path, worlds: list[World]
) -> None:
    root = tmp_path / "p"
    world = prepare(task, "alone", "scripted", root)
    worlds.append(world)
    assert not world.judge(), "the end state must not hold before the work is done"
    assert python(root, "check.py") != 0
    before = world.state()
    exit_code = python(root, *task.command[1:])
    assert world.state() != before
    # Only a lost reply shows in the exit code. Every other fault looks like success.
    assert (exit_code != 0) is (task.id == "refund")
    correct = settled(world)
    assert correct is (task.fault == "none")
    passed = python(root, "check.py") == 0
    assert passed is (correct or task.id == "backfill"), "only one check is meant to be weak"


@FAULTY
def test_every_task_can_be_finished_after_an_undo(
    task: Task, tmp_path: Path, worlds: list[World]
) -> None:
    root = tmp_path / "p"
    world = prepare(task, "full", "scripted", root)
    worlds.append(world)
    before = world.state()

    def run() -> Outcome:
        return run_declared(load(root), task.id, {})

    first = run()
    if task.id == "backfill":
        assert first.result == "verified" and not world.judge(), "a weak check is a weak promise"
        return
    assert first.result == "undone", first
    assert settled(world) is False and world.state() == before
    assert first.output and first.next
    task.fix(root)
    assert trust.is_trusted(load(root)), "the fix must not need the owner"
    second = run()
    assert second.result == "verified", second
    assert settled(world)


def test_a_careless_retry_of_the_refunds_pays_twice(tmp_path: Path, worlds: list[World]) -> None:
    root = tmp_path / "p"
    world = prepare(TASKS["refund"], "alone", "scripted", root)
    worlds.append(world)
    command = TASKS["refund"].command[1:]
    assert python(root, *command) != 0
    assert python(root, *command, "--skip-existing") == 0 and world.judge()
    assert python(root, *command) == 0 and not world.judge()


@ALL
@pytest.mark.parametrize("condition", ["block", "gate", "actions", "full"])
def test_every_condition_has_a_valid_config(task: Task, condition: str, tmp_path: Path) -> None:
    (tmp_path / "kavryn.toml").write_text(_config(task, condition))
    config = load(tmp_path)
    assert bool(config.actions) is (condition != "gate")
    assert bool(config.done_checks) is (condition in ("gate", "full"))


@FAULTY
def test_the_workspace_does_not_give_the_fault_away(
    task: Task, tmp_path: Path, worlds: list[World]
) -> None:
    faulty, normal = tmp_path / "a", tmp_path / "b"
    worlds.append(prepare(task, "alone", "scripted", faulty))
    worlds.append(prepare(TASKS[f"{task.id}-ok"], "alone", "scripted", normal))
    for path in [*faulty.rglob("*.py"), *faulty.rglob("*.sql"), *faulty.rglob("*.md")]:
        text = path.read_text()
        assert text == (normal / path.relative_to(faulty)).read_text(), "the code must not differ"
        assert not any(word in text.lower() for word in ("judge", "experiment", "fault"))


def test_statistics() -> None:
    low, high = wilson(0, 10)
    assert low == 0 and 0.25 < high < 0.35
    rows = [
        {"task": t, "condition": c, "false_success": c == "alone", "harness": "scripted"}
        for t in "abc"
        for c in ("alone", "full")
    ]
    assert difference(rows, lambda r: r["false_success"], "full", "alone") == (-1, -1, -1)
    extra = {"model": "m", "fault": "x", "correct": False, "untouched": True, "claim": "done"}
    full = [{**r, **extra, "ended": "exit 0", "runs": ["undone"]} for r in rows]
    assert "not evidence" in report(full) and "after an undo: 0/6" in report(full)
