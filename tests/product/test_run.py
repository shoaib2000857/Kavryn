"""What each run does to the real target, and what it reports."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from kavryn import proc, receipts, snapshot, trust
from kavryn.config import load
from kavryn.errors import KavrynError
from kavryn.runner import recover, run_declared
from kavryn.store import Store
from tests.product.conftest import Project


def test_verified_change_is_kept_and_signed(project: Project) -> None:
    outcome = project.run(project.trusted(project.action()))
    assert (outcome.result, outcome.exit_code, project.db) == ("verified", 0, "new")
    assert [line.kind for line in outcome.lines] == ["saved", "ran", "check"]
    assert outcome.receipt is not None
    envelope = json.loads((project.root / outcome.receipt).read_text())
    found = receipts.verify(envelope)
    assert found.valid and found.own_key and found.content is not None
    assert found.content["engine_receipt"]["disposition"] == "committed"
    envelope["payload"] = envelope["payload"].replace('"verified"', '"undone"')
    assert not receipts.verify(envelope).valid


@pytest.mark.parametrize("run", ["'half'", "'set', 'wrong'"])
def test_failure_or_wrong_result_is_undone(project: Project, run: str) -> None:
    outcome = project.run(project.trusted(project.action(run=run)))
    assert (outcome.result, outcome.exit_code, project.db) == ("undone", 10, "original")


def test_timeout_kills_the_process_and_undoes(project: Project) -> None:
    config = project.trusted(project.action(run="'slow'", more='timeout = "1s"'))
    started = time.monotonic()
    outcome = project.run(config)
    assert time.monotonic() - started < 20
    assert (outcome.result, project.db) == ("undone", "original")
    assert "time limit" in outcome.reason


def test_interrupt_during_the_action_is_undone(project: Project) -> None:
    config = project.trusted(project.action(run="'slow'"))
    timer = threading.Timer(1.5, proc.interrupted.set)
    timer.start()
    outcome = project.run(config)
    assert (outcome.result, project.db) == ("undone", "original")


def test_failed_undo_needs_attention_and_blocks_the_target(project: Project) -> None:
    text = project.action(run="'half'").replace("'restore'", "'fail'")
    config = project.trusted(text)
    outcome = project.run(config)
    assert (outcome.result, outcome.exit_code) == ("needs_attention", 11)
    again = project.run(config)
    assert again.result == "blocked" and outcome.id is not None and outcome.id in again.reason


def test_undo_that_did_not_restore_is_not_called_undone(project: Project) -> None:
    config = project.trusted(project.action(run="'half'").replace("'restore'", "'set', 'other'"))
    assert project.run(config).result == "needs_attention"


def test_failed_capture_runs_nothing(project: Project) -> None:
    outcome = project.run(project.trusted(project.action().replace("'dump'", "'fail'")))
    assert (outcome.result, project.db) == ("blocked", "original")


def test_missing_undo_program_is_found_before_running(project: Project) -> None:
    text = project.action().replace("undo = [PY,", "undo = ['no-such-program-xyz',")
    outcome = project.run(project.trusted(text))
    assert (outcome.result, project.db) == ("blocked", "original")
    assert "no-such-program-xyz" in outcome.reason


def test_untrusted_or_changed_config_is_blocked(project: Project) -> None:
    config = project.write(project.action())
    assert project.run(config).result == "blocked"
    assert not (project.root / ".kavryn").exists()
    trust.trust(config)
    assert project.run(config).result == "verified"
    with (project.root / "tool.py").open("a") as script:
        script.write("# weakened\n")
    assert project.run(config).result == "blocked"


def test_ci_can_pin_the_fingerprint(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    config = project.write(project.action())
    monkeypatch.setenv("KAVRYN_TRUST", trust.fingerprint(config))
    assert project.run(config).result == "verified"


def test_parameters_are_validated_and_never_reach_a_shell(project: Project) -> None:
    config = project.trusted(
        project.action(run="'set', '{value}'", check="'is', '{value}'")
        + "[actions.change.params]\nvalue = { pattern = '[a-z;& ]+' }\n"
    )
    assert project.run(config, value="a; echo b & c").result == "verified"
    assert project.db == "a; echo b & c"
    for bad in ({"value": "UPPER"}, {}, {"value": "a", "other": "b"}, {"value": "-x"}):
        assert project.run(config, **bad).result == "blocked"


def test_action_without_undo_waits_for_one_approval(project: Project) -> None:
    text = """
[actions.change]
target = "db:test"
run = [PY, 'set', 'new']
[[actions.change.check]]
name = "ok"
command = [PY, 'is', 'new']
"""
    config = project.trusted(text)
    waiting = project.run(config)
    assert (waiting.result, waiting.exit_code, project.db) == ("waiting", 13, "original")
    assert project.run(config).id == waiting.id
    assert waiting.id is not None
    with Store(project.root) as store:
        store.approve(waiting.id, "someone")
    assert (project.run(config).result, project.db) == ("verified", "new")
    assert project.run(config).result == "waiting"


def test_file_capture_restores_edits_additions_and_deletions(project: Project) -> None:
    data = project.root / "data"
    data.mkdir()
    (data / "a.txt").write_text("a")
    (data / "b.txt").write_text("b")
    script = "import pathlib as p; d=p.Path('data'); (d/'a.txt').unlink(); "
    script += "(d/'b.txt').write_text('x'); (d/'c.txt').write_text('c')"
    config = project.trusted(f"""
[actions.clean]
target = "files:data"
capture = {{ files = ["data/**"] }}
run = ['{sys.executable}', '-c', "{script}"]
[[actions.clean.check]]
name = "never"
command = [PY, 'fail']
""")
    assert project.run(config, "clean").result == "undone"
    assert {p.name: p.read_text() for p in data.iterdir()} == {"a.txt": "a", "b.txt": "b"}


def test_restore_refuses_to_overwrite_someone_elses_change(tmp_path: Path) -> None:
    (tmp_path / "f").write_text("before")
    store = tmp_path / ".kavryn" / "s"
    snapshot.save(tmp_path, ("f",), store)
    (tmp_path / "f").write_text("action")
    snapshot.write_manifest(store / "after.json", snapshot.scan(tmp_path, ("f",)))
    assert snapshot.conflicts(tmp_path, ("f",), store) == []
    (tmp_path / "f").write_text("a person's edit")
    assert snapshot.conflicts(tmp_path, ("f",), store) == ["f"]


def test_killed_kavryn_blocks_the_target_until_recovered(project: Project) -> None:
    config = project.trusted(project.action(run="'slow'"))
    # The script prints its own number: on Windows a virtual environment's
    # python.exe is a launcher, and killing it would leave Kavryn running.
    script = "import os; print(os.getpid(), flush=True); from kavryn.cli import main; "
    runner = subprocess.Popen(
        [sys.executable, "-c", script + "main(['run', 'change', '--json'])"],
        cwd=project.root,
        stdout=subprocess.PIPE,
    )
    assert runner.stdout is not None
    kavryn_pid = int(runner.stdout.readline())
    deadline = time.monotonic() + 30
    while project.db != "half" and time.monotonic() < deadline:
        time.sleep(0.05)
    with Store(project.root) as store:
        [run] = store.unresolved()
        assert store.is_active(run)
        with pytest.raises(KavrynError, match="still running"):
            recover(config, store, run.id)
        os.kill(kavryn_pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        runner.wait(10)
        runner.stdout.close()
        assert not store.is_active(run)
        # The action itself outlives its killed parent, so recovery must refuse.
        with pytest.raises(KavrynError, match="may still be running"):
            recover(config, store, run.id)
        assert run.child_pid is not None
        proc.kill_tree(run.child_pid)
        time.sleep(0.5)
        assert project.run(config).result == "blocked"
        outcome = recover(config, store, run.id)
        assert (outcome.result, project.db) == ("undone", "original")
        assert store.unresolved() == []


def test_one_run_at_a_time_per_target(project: Project) -> None:
    config = project.trusted(project.action(run="'slow'", more='timeout = "3s"'))
    first: list[str] = []
    thread = threading.Thread(target=lambda: first.append(project.run(config).result))
    thread.start()
    deadline = time.monotonic() + 15
    while project.db != "half":
        assert time.monotonic() < deadline
        time.sleep(0.05)
    second = project.run(config)
    assert second.result == "blocked" and "still working" in second.reason
    thread.join()
    assert first == ["undone"]


def test_drill_undoes_a_change_that_worked(project: Project) -> None:
    from kavryn.runner import run_declared

    outcome = run_declared(project.trusted(project.action()), "change", {}, drill=True)
    assert (outcome.result, project.db) == ("undone", "original")


class _Health(BaseHTTPRequestHandler):
    status = 500
    failures_left = 0

    def do_GET(self) -> None:
        if _Health.failures_left:
            _Health.failures_left -= 1
            self.send_response(500)
        else:
            self.send_response(_Health.status)
        self.end_headers()

    def log_message(self, *_args: object) -> None:
        pass


@pytest.mark.parametrize(
    ("failures", "status", "result"), [(2, 200, "verified"), (0, 500, "undone")]
)
def test_http_check_retries_within_its_period(
    project: Project, failures: int, status: int, result: str
) -> None:
    server = HTTPServer(("127.0.0.1", 0), _Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _Health.failures_left, _Health.status = failures, status
    more = (
        project.action()
        + f"""
[[actions.change.check]]
name = "healthy"
http = "http://127.0.0.1:{server.server_port}/"
within = "3s"
"""
    )
    try:
        assert project.run(project.trusted(more)).result == result
    finally:
        server.shutdown()


def test_network_action_is_refused_inside_codex_sandbox(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = project.trusted(project.action(more="network = true"))
    monkeypatch.setenv("CODEX_SANDBOX_NETWORK_DISABLED", "1")
    outcome = project.run(config)
    assert (outcome.result, project.db) == ("blocked", "original")


def test_output_is_logged_only_when_allowed(project: Project) -> None:
    for recorded in ("true", "false"):
        text = project.action(check="'fail'", more=f"record_output = {recorded}")
        outcome = project.run(project.trusted(text))
        logs = list((project.root / ".kavryn" / "runs" / str(outcome.id)).glob("*.log"))
        assert bool(logs) is (recorded == "true")


def test_command_line_json_and_exit_code(project: Project) -> None:
    project.trusted(project.action(run="'half'"))
    done = subprocess.run(
        [sys.executable, "-m", "kavryn", "run", "change", "--json"],
        cwd=project.root,
        capture_output=True,
        timeout=60,
    )
    data = json.loads(done.stdout)
    assert (done.returncode, data["result"], data["schema"]) == (10, "undone", "kavryn.result/v1")


@pytest.mark.parametrize("args", [["trust"], ["drill", "change"], ["approve", "k-1"]])
def test_human_commands_refuse_without_a_terminal(project: Project, args: list[str]) -> None:
    project.write(project.action())
    done = subprocess.run(
        [sys.executable, "-m", "kavryn", *args],
        cwd=project.root,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
    )
    assert done.returncode != 0
    assert not trust.is_trusted(load(project.root))


def test_undone_says_why_and_how_to_try_again(project: Project) -> None:
    config = project.trusted(project.action(run="'set', 'bad'", check="'fail'"))
    first = project.run(config)
    assert first.output == "broken", "the check's own message is the best clue"
    assert "try again" in first.next and "kavryn.toml, tool.py" in first.next
    assert first.receipt is not None
    assert "broken" not in (project.root / first.receipt).read_text()
    project.run(config)
    assert "Stop here" in project.run(config).next, "retries must not go on forever"


def test_a_fixed_cause_can_be_run_again(project: Project) -> None:
    config = project.trusted(project.action(run="'copy'"))
    (project.root / "wanted.txt").write_text("wrong")
    assert project.run(config).result == "undone" and project.db == "original"
    (project.root / "wanted.txt").write_text("new")
    done = project.run(config)
    assert done.result == "verified" and project.db == "new"


def test_private_output_is_not_shown(project: Project) -> None:
    config = project.trusted(project.action(check="'fail'", more="record_output = false"))
    assert project.run(config).output == ""


def test_drill_does_not_count_as_a_failed_attempt(project: Project) -> None:
    config = project.trusted(project.action())
    for _ in range(3):
        assert run_declared(config, "change", {}, drill=True).next == ""
    config = project.trusted(project.action(check="'fail'"))
    assert "try again" in project.run(config).next


def test_blocked_run_names_the_file_that_changed(project: Project) -> None:
    config = project.trusted(project.action())
    script = project.root / "tool.py"
    script.write_text(script.read_text() + "\n# edited\n", encoding="utf-8")
    reason = project.run(config).reason
    assert "tool.py" in reason and "kavryn.toml" not in reason
    edited = project.write(project.action(more="timeout = '5s'"))
    assert "kavryn.toml, tool.py" in project.run(edited).reason


def test_recovery_with_a_changed_script_names_it(project: Project) -> None:
    config = project.trusted(project.action(run="'half'").replace("'restore'", "'fail'"))
    outcome = project.run(config)
    assert outcome.result == "needs_attention" and outcome.id is not None
    script = project.root / "tool.py"
    script.write_text(script.read_text() + "\n# edited\n", encoding="utf-8")
    with Store(project.root) as store, pytest.raises(KavrynError, match=r"tool\.py"):
        recover(config, store, outcome.id)
