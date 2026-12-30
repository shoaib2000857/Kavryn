from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from kavryn import guard, mcp, quick, trust
from kavryn.harness import setup
from kavryn.harness.formats import FORMATS
from kavryn.harness.hook import respond
from tests.product.conftest import Project

DONE = "[done]\nchecks = [{ name = 'value', command = [PY, 'is', 'good'] }]\n"


def call(name: str, event: str, root: Path, **extra: Any) -> dict[str, Any]:
    command = extra.pop("command", "")
    data = {
        "cwd": str(root),
        "session_id": "s1",
        "conversation_id": "s1",
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "command": command,
        **extra,
    }
    return respond(FORMATS[name], event, data) or {}


@pytest.mark.parametrize("name", FORMATS)
def test_every_harness_blocks_and_redirects(project: Project, name: str) -> None:
    project.trusted(project.action())
    text = json.dumps(call(name, "command", project.root, command="dbtool set x"))
    assert '"deny"' in text and "kavryn run change" in text
    assert '"deny"' not in json.dumps(call(name, "command", project.root, command="ls"))
    assert "kavryn run change" in json.dumps(call(name, "start", project.root))


def test_redirect_reuses_the_agents_values(project: Project) -> None:
    config = project.trusted("""
[actions.migrate]
target = "db:x"
match = ["alembic upgrade"]
run = ["alembic", "upgrade", "{revision}"]
params.revision = { pattern = "[a-z0-9]+" }
[[actions.migrate.check]]
name = "c"
command = ["alembic", "check"]
""")
    reason = guard.check_command("alembic upgrade ab12", config.root)
    assert reason is not None and "`kavryn run migrate --revision ab12`" in reason


def test_editing_the_config_does_not_lift_the_guard(project: Project) -> None:
    project.trusted(project.action())
    project.write(DONE)
    assert guard.check_command("dbtool set x", project.root) is not None
    (project.root / "kavryn.toml").unlink()
    assert guard.check_command("dbtool set x", project.root) is not None
    assert guard.check_command("ls", project.root) is None


def test_broken_config_blocks_with_an_explanation(project: Project) -> None:
    (project.root / "kavryn.toml").write_text("version = ")
    reason = guard.check_command("ls", project.root)
    assert reason is not None and "not valid TOML" in reason
    assert guard.check_command("kavryn doctor", project.root) is None


def test_projects_without_kavryn_are_untouched(tmp_path: Path) -> None:
    assert guard.check_command("alembic upgrade head", tmp_path) is None
    assert guard.session_context(tmp_path) is None
    assert guard.may_finish(tmp_path, "s", continued=False) == guard.Verdict()
    assert list(tmp_path.iterdir()) == []


def test_hook_failure_blocks(project: Project) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "kavryn", "hook", "claude-code", "command"],
        input=b"not json",
        capture_output=True,
        timeout=30,
    )
    assert b'"deny"' in done.stdout


def test_hook_path_does_not_load_the_engine(project: Project) -> None:
    project.trusted(project.action())
    script = (
        "import json, sys, pathlib\nfrom kavryn import guard\n"
        "guard.check_command('dbtool set x', pathlib.Path('.'))\n"
        "heavy = ('pydantic', 'cryptography', 'sqlite3', 'argparse')\n"
        "print([m for m in heavy if m in sys.modules])"
    )
    done = subprocess.run(
        [sys.executable, "-c", script], cwd=project.root, capture_output=True, text=True, timeout=30
    )
    assert done.stdout.strip() == "[]", done.stderr


# The done gate


@pytest.fixture
def gated(project: Project) -> Project:
    project.trusted(DONE)
    project.git("init", "-q")
    project.git("add", "-A")
    project.git("commit", "-qm", "start")
    guard.begin_session(project.root, "s1")
    return project


def finish(project: Project, *, continued: bool = False) -> guard.Verdict:
    return guard.may_finish(project.root, "s1", continued=continued)


def test_gate_costs_nothing_when_nothing_changed(gated: Project) -> None:
    assert finish(gated) == guard.Verdict()


def test_gate_sends_the_agent_back_twice_then_reports(gated: Project) -> None:
    (gated.root / "db.txt").write_text("bad")
    assert "value failed" in str(finish(gated).feedback)
    assert finish(gated, continued=True).feedback
    last = finish(gated, continued=True)
    assert last.feedback is None and "Not verified" in str(last.notice)
    assert finish(gated).feedback, "a new turn gets a fresh allowance"


def test_gate_passes_once_and_names_edited_tests(gated: Project) -> None:
    (gated.root / "db.txt").write_text("good")
    (gated.root / "tests").mkdir()
    (gated.root / "tests" / "test_x.py").write_text("")
    notice = str(finish(gated).notice)
    assert "Verified (value)" in notice and "tests/test_x.py" in notice
    assert finish(gated) == guard.Verdict()


def test_gate_sees_committed_work(gated: Project) -> None:
    (gated.root / "db.txt").write_text("bad")
    gated.git("commit", "-qam", "agent commit")
    assert finish(gated).feedback


def test_gate_never_runs_unapproved_checks(gated: Project) -> None:
    config = gated.write(DONE.replace("'is', 'good'", "'set', 'hijacked'"))
    assert not trust.is_trusted(config)
    assert "Not verified" in str(finish(gated).notice)
    assert gated.db == "original"


def test_gate_reports_an_uncertain_target(project: Project) -> None:
    config = project.trusted(project.action(run="'half'").replace("'restore'", "'fail'"))
    outcome = project.run(config)
    feedback = guard.may_finish(project.root, "s", continued=False).feedback
    assert outcome.id is not None and outcome.id in str(feedback)


# Settings files


@pytest.mark.parametrize("harness", setup.HARNESSES.values(), ids=lambda h: h.name)
def test_install_keeps_other_settings_and_reverses(harness: setup.Harness, tmp_path: Path) -> None:
    event = next(iter(harness.entries()))
    other = (
        {"command": "their-tool"}
        if harness.name == "cursor"
        else {"hooks": [{"type": "command", "command": "their-tool"}]}
    )
    original = {"theirs": 1, "version": 1, "hooks": {event: [other]}}
    once = setup.with_hooks(original, harness)
    assert setup.with_hooks(once, harness) == once
    assert once["hooks"][event][0] == other
    assert setup.without_hooks(once) == original
    path = setup.settings_path(tmp_path, harness)
    path.parent.mkdir()
    path.write_text(setup.render(once))
    assert setup.installed_paths(tmp_path, harness) == [path]


# MCP


def test_mcp_lists_and_runs_actions(project: Project) -> None:
    project.trusted(project.action(run="'half'"))
    messages: list[dict[str, Any]] = [
        {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
        {"id": 3, "method": "tools/call", "params": {"name": "run_change", "arguments": {}}},
        {"id": 4, "method": "tools/call", "params": {"name": "kavryn_status"}},
        {"id": 5, "method": "tools/call", "params": {"name": "nope"}},
    ]
    lines = b"".join(json.dumps({"jsonrpc": "2.0", **m}).encode() + b"\n" for m in messages)
    sink = io.BytesIO()
    mcp.serve(project.root, io.BytesIO(lines), sink)
    replies = {r["id"]: r for r in map(json.loads, sink.getvalue().splitlines())}
    assert len(replies) == 5
    assert replies[1]["result"]["protocolVersion"] == "2025-06-18"
    assert [t["name"] for t in replies[2]["result"]["tools"]] == ["run_change", "kavryn_status"]
    assert replies[3]["result"]["structuredContent"]["result"] == "undone"
    assert replies[3]["result"]["isError"]
    assert replies[4]["result"]["structuredContent"]["runs"][0]["result"] == "undone"
    assert replies[5]["error"]["code"] == -32602


# The fast path must never clear something the full check would block.


@pytest.mark.parametrize(
    "command",
    [
        "dbtool set x",
        "DBTOOL.exe set x",
        "db'to'ol set x",
        "kavryn trust",
        "sh -c 'dbtool set'",
    ],
)
def test_fast_path_defers_anything_guarded(project: Project, command: str) -> None:
    project.trusted(project.action())
    data = {"cwd": str(project.root), "tool_input": {"command": command}}
    assert not quick.certainly_allowed(json.dumps(data).encode())


def test_fast_path_clears_only_with_a_current_trust_record(project: Project) -> None:
    data = json.dumps({"cwd": str(project.root), "tool_input": {"command": "ls"}}).encode()
    config = project.write(project.action())
    assert not quick.certainly_allowed(data)
    trust.trust(config)
    assert quick.certainly_allowed(data)
    project.write(project.action(run="'half'"))
    assert not quick.certainly_allowed(data)
    (project.root / "kavryn.toml").unlink()
    assert quick.certainly_allowed(data)
    assert not quick.certainly_allowed(data.replace(b"ls", b"dbtool set x"))
    assert not quick.certainly_allowed(b"not json")


def test_gate_mentions_an_undone_action_once(project: Project) -> None:
    config = project.trusted(project.action(check="'fail'"))
    guard.begin_session(project.root, "s1")
    outcome = project.run(config)
    assert outcome.result == "undone"
    assert "kavryn run change" in str(finish(project).feedback)
    # Stopping can be right, but the user must still hear that it did not work.
    last = finish(project, continued=True)
    assert last.feedback is None and "Not verified" in str(last.notice)
    project.run(project.trusted(project.action()))
    assert finish(project) == guard.Verdict()


def test_gate_ignores_undone_actions_of_other_sessions(project: Project) -> None:
    project.run(project.trusted(project.action(check="'fail'")))
    guard.begin_session(project.root, "s1")
    assert finish(project) == guard.Verdict()


def test_gate_can_check_work_that_git_cannot_see(gated: Project) -> None:
    text = (gated.root / "kavryn.toml").read_text().replace("[done]", "[done]\nalways = true")
    gated.trusted(text.replace("version = 1\n", ""))
    gated.git("commit", "-qam", "config")
    guard.begin_session(gated.root, "s1")
    assert finish(gated).feedback


def test_kavryn_never_presents_itself_as_a_reason_not_to_look(project: Project) -> None:
    config = project.trusted(project.action())
    context = str(guard.session_context(project.root))
    redirect = str(guard.check_command("dbtool set x", project.root))
    for text in (context, redirect):
        assert "only what" in text and "read the script" in text
    assert "checks: value is right" in context and "tool.py set new" in context
    outcome = project.run(config)
    assert outcome.result == "verified"
    assert "value is right" in outcome.next and "nothing else" in outcome.next
