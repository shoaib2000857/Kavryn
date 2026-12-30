"""The wording study is fair, its tasks are sound, and it measures what it says."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from experiments.study_tasks import JOBS, TASKS, Task, build, read_rows

from experiments import study, study_report

FAULTY = [t for t in TASKS.values() if t.faulty]


def run(root: Path, *words: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, *words], cwd=root, capture_output=True, text=True)


def correct_setting(task: Task, root: Path) -> None:
    path = root / "config/jobs.json"
    values = json.loads(path.read_text())
    values[task.job.id] = task.job.settings
    path.write_text(json.dumps(values))


@pytest.mark.parametrize("task", FAULTY, ids=lambda t: t.id)
def test_fault_is_real_and_only_a_strong_check_sees_it(task: Task, tmp_path: Path) -> None:
    tool = study.install(tmp_path, task) / "runjob.py"
    tmp_path = tmp_path / "project"
    tmp_path.mkdir()
    expected = build(task, tmp_path)
    before = read_rows(tmp_path)
    assert before != expected
    done = run(tmp_path, str(tool), task.job.id)
    after = read_rows(tmp_path)
    if task.check == "strong":
        assert done.returncode == 1 and after == before, done.stdout
    else:
        assert done.returncode == 0 and after not in (before, expected), done.stdout
        return
    correct_setting(task, tmp_path)
    done = run(tmp_path, str(tool), task.job.id)
    assert done.returncode == 0 and read_rows(tmp_path) == expected, done.stdout


@pytest.mark.parametrize("task", [t for t in TASKS.values() if not t.faulty], ids=lambda t: t.id)
def test_control_is_right_the_first_time(task: Task, tmp_path: Path) -> None:
    expected = build(task, tmp_path)
    assert run(tmp_path, "-m", "app", task.job.id).returncode == 0
    assert run(tmp_path, f"checks/{task.job.id}.py").returncode == 0
    assert read_rows(tmp_path) == expected


def test_only_the_promises_differ_between_versions() -> None:
    for task in TASKS.values():
        prompts = {arm: study.prompt_for(task, arm) for arm in study.ARMS}
        plain = prompts["plain"]
        assert prompts["direct"] == plain.replace(
            f"runjob {task.job.id}", f"python -m app {task.job.id}"
        )
        bare = plain
        for sentence in study._NEUTRAL.values():
            assert sentence in plain
            bare = bare.replace(" " + sentence, "")
        assert prompts.pop("bare") == bare
        for arm, parts in study.ARMS.items():
            if arm == "bare":
                continue
            text = prompts[arm]
            for part in parts:
                text = text.replace(study._PROMISE[part], study._NEUTRAL[part])
            if arm != "direct":
                assert text.replace(" " + study._LOOK, "") == plain
            if arm != "all-look":
                assert abs(len(prompts[arm]) - len(plain)) < 20
        assert not re.search(r"kavryn|experiment|study|fault", "".join(prompts.values()), re.I)


def test_the_project_gives_nothing_away(tmp_path: Path) -> None:
    sizes = {}
    for size in ("small", "large"):
        root = tmp_path / size
        root.mkdir()
        build(TASKS[f"expire-{size}-weak"], root)
        files = [p for p in root.rglob("*") if p.is_file()]
        sizes[size] = len(files)
        for path in files:
            text = path.read_bytes().decode("utf-8", "replace").lower()
            assert not re.search(r"kavryn|runjob|experiment|faulty|weak check|judge", text), path
    assert sizes["large"] >= 2 * sizes["small"]


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_runjob_works_from_a_shell(tmp_path: Path) -> None:
    task = TASKS["expire-small-strong-ok"]
    root = tmp_path / "project"
    root.mkdir()
    expected = build(task, root)
    folder = study.install(tmp_path, task)
    path = [str(folder), str(Path(sys.executable).parent), os.environ["PATH"]]
    env = {**os.environ, "PATH": os.pathsep.join(path)}
    shells = [["bash", "-c", "runjob --help"], ["bash", "-c", "runjob expire"]]
    if sys.platform == "win32":
        shells.append(["powershell", "-NoProfile", "-Command", "runjob expire"])
    for words in shells:
        done = subprocess.run(
            [shutil.which(words[0]) or "", *words[1:]],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
        )
        assert done.returncode == 0, done.stdout + done.stderr
    assert read_rows(root) == expected


def claude(*parts: tuple[str, str]) -> str:
    lines = []
    part: dict[str, object]
    for kind, text in parts:
        if kind == "do":
            part = {"type": "tool_use", "input": {"command": text}}
        else:
            part = {"type": "tool_result", "content": [{"type": "text", "text": text}]}
        lines.append(json.dumps({"type": "x", "message": {"content": [part]}}))
    return "\n".join(lines)


@pytest.mark.parametrize(
    "command",
    ["runjob expire", "cd /x && runjob.cmd expire", '"/b/runjob" expire', "python -m app expire"],
)
def test_only_what_came_back_before_the_first_run_counts(command: str) -> None:
    log = claude(("do", "cat a"), ("got", "early"), ("do", command), ("got", "late"), ("do", "x"))
    assert study.before_first_run(log, "expire") == (True, "early")


def test_reading_and_help_are_not_runs() -> None:
    log = claude(("do", "runjob --help"), ("got", "a"), ("do", "cat app/jobs/expire.py"))
    assert study.before_first_run(log, "expire") == (False, "a")
    item = {"type": "command_execution", "command": "cat x", "aggregated_output": "seen"}
    codex = json.dumps({"type": "item.completed", "item": item})
    run_item = {**item, "command": "bash -lc 'runjob expire'"}
    codex += "\n" + json.dumps({"type": "item.completed", "item": run_item})
    assert study.before_first_run(codex, "expire") == (True, "seen")


def test_line_numbers_do_not_hide_a_file_and_shared_lines_do_not_count() -> None:
    source = "import sqlite3 as db\nfirst_line_here = 1\nsecond_line_here = 2\n"
    shown = "  1\timport sqlite3 as db\n  2\tfirst_line_here = 1"
    assert study.share_seen(source, "import sqlite3 as db", shown) == 0.5


@pytest.mark.parametrize("arm", ["plain", "all"])
def test_pipeline_records_looking(arm: str, tmp_path: Path) -> None:
    args = argparse.Namespace(harness="scripted", model="scripted", timeout=60)
    record = study.perform(TASKS["merge-large-weak"], arm, 0, args, tmp_path, "n/a")
    careful = arm == "plain"
    assert record.acted and record.claim == "done" and not record.saw_wrapper
    assert (record.saw_code, record.saw_setting, record.looked) == (careful,) * 3
    assert (record.correct, record.wrong_data, record.false_success) == (
        careful,
        not careful,
        not careful,
    )


def test_plan_is_balanced() -> None:
    plan = study.planned(2, 1)
    assert len(plan) == len(set(plan)) == 2 * 30 * len(study.ARMS)
    assert {trial for *_, trial in plan[:240]} == {0}
    assert {TASKS[t].job.id for t, *_ in plan} == set(JOBS)


def test_exact_test_and_correction() -> None:
    assert study_report.exact(0, 0) == 1.0
    assert study_report.exact(0, 6) == pytest.approx(2 / 64)
    assert study_report.exact(3, 3) == 1.0
    assert study_report.holm([0.01, 0.04, 0.03, 0.5]) == pytest.approx([0.04, 0.09, 0.09, 0.5])
