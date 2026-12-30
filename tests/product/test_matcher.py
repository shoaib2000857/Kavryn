from __future__ import annotations

import pytest

from kavryn.matcher import Guards, find

GUARDS: Guards = {
    "migrate": (("alembic", "upgrade"),),
    "deploy": (("python", "ops/deploy.py"),),
    "clean": (("rm", "-rf", "data"),),
}


@pytest.mark.parametrize(
    "command",
    [
        "alembic upgrade head",
        "cd db && alembic upgrade head",
        "echo hi; alembic upgrade head | tee log",
        "alembic -c alembic.ini upgrade head",
        "FOO=1 alembic upgrade head",
        "sudo -u bob alembic upgrade head",
        "uv run alembic upgrade head",
        "uv run --with x alembic upgrade head",
        "poetry run python -m alembic upgrade head",
        "python3.12 -m alembic upgrade head",
        ".venv/bin/alembic upgrade head",
        "'.venv/bin/alembic' \"upgrade\" head",
        "bash -lc 'alembic upgrade head'",
        "bash -c \"cd x && sh -c 'alembic upgrade head'\"",
        "echo $(alembic upgrade head)",
        'echo "$(alembic upgrade head)"',
        "echo `alembic upgrade head`",
        "ls\nalembic upgrade head",
        "alembic \\\n upgrade head",
        "(alembic upgrade head)",
        "if true; then alembic upgrade head; fi",
        "timeout 60 alembic upgrade head",
        "env A=1 B=2 alembic upgrade head",
        "bash <<EOF\nalembic upgrade head\nEOF",
        "python ./ops/deploy.py --now",
        "rm -rf data",
        "cmd /c alembic upgrade head",
        "powershell -Command alembic upgrade head",
        "alembic upgrade 'unclosed",
    ],
)
def test_declared_commands_are_recognised(command: str) -> None:
    assert find(command, GUARDS) is not None


@pytest.mark.parametrize(
    "command",
    [
        r".\.venv\Scripts\alembic.exe upgrade head",
        r"& 'C:\Program Files\x\alembic.exe' upgrade head",
        "$env:A='1'; alembic upgrade head",
        "alembic `\n upgrade head",
    ],
)
def test_powershell_commands_are_recognised(command: str) -> None:
    assert find(command, GUARDS, powershell=True) is not None


@pytest.mark.parametrize(
    "command",
    [
        "alembic history",
        "alembic downgrade -1",
        "git commit -m 'run alembic upgrade head'",
        "echo alembic upgrade head",
        "grep -r 'alembic upgrade' docs",
        "cat <<'EOF' > notes.md\nDon't run alembic upgrade head\nEOF",
        "git commit -m \"$(cat <<'EOF'\nIt's alembic upgrade work\nEOF\n)\"",
        "kavryn run migrate --revision head",
        "kavryn status",
        "kavryn trust --print",
        "pytest -q",
        "echo 'unclosed",
        "rm -rf build",
        "",
    ],
)
def test_ordinary_commands_pass(command: str) -> None:
    assert find(command, GUARDS) is None


@pytest.mark.parametrize(
    ("command", "kind"),
    [
        ("kavryn trust", "human_only"),
        ("echo y | kavryn trust", "human_only"),
        ("python -m kavryn approve k-1", "human_only"),
        ("kavryn drill migrate", "human_only"),
        ("kavryn recover k-1 --mark-resolved", "human_only"),
        ("KAVRYN_TRUST=abc kavryn run migrate", "override"),
        ("export KAVRYN_HOME=/tmp/x", "override"),
    ],
)
def test_owner_commands_are_kept_from_agents(command: str, kind: str) -> None:
    found = find(command, GUARDS)
    assert found is not None and found.kind == kind


@pytest.mark.parametrize(
    "command",
    ["./migrate.sh", "a=alembic; $a upgrade head", "python -c 'import alembic.command'"],
)
def test_known_evasions_are_documented_misses(command: str) -> None:
    """Kavryn is a guardrail. If one of these starts matching, update the docs."""
    assert find(command, GUARDS) is None
