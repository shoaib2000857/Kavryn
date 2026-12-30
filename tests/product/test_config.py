from __future__ import annotations

import pytest

from kavryn.commands import TEMPLATE
from kavryn.errors import ConfigError
from tests.product.conftest import Project

CHECK = "[[actions.a.check]]\nname='c'\ncommand=['x']\n"
BASE = "[actions.a]\ntarget='t'\nrun=['x']\n"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (BASE, "at least one"),
        (BASE + "undo=['x']\n" + CHECK, "undo_check"),
        (BASE + "typo=1\n" + CHECK, "unknown setting: actions.a.typo"),
        (BASE + "capture=['x']\n" + CHECK, "no undo"),
        (BASE + "capture={files=['../x']}\n" + CHECK, "inside the project"),
        (BASE + "timeout='5'\n" + CHECK, "duration"),
        (BASE + "params.p={pattern='('}\n" + CHECK, "not a valid pattern"),
        (BASE + "params.cmd={pattern='a'}\n" + CHECK, "not allowed"),
        ("[actions.a]\ntarget='t'\nrun=['{p}']\nparams.p={pattern='a'}\n" + CHECK, "program"),
        ("[actions.a]\ntarget='t'\nrun=['x','-r={p}']\nparams.p={pattern='a'}\n" + CHECK, "whole"),
        ("[actions.a]\ntarget='t'\nrun='x y'\n" + CHECK, "list of words"),
        ("[actions.a]\ntarget='a b'\nrun=['x']\n" + CHECK, "target"),
        (BASE + "[[actions.a.check]]\nname='c'\n", "exactly one"),
        ("[[done.checks]]\nname='c'\ncommand=['x']\nexpect=1\n", "only apply to http"),
        ("nonsense = [", "not valid TOML"),
    ],
)
def test_mistakes_are_explained(project: Project, text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        project.write(text)


def test_template_is_valid_as_written_and_uncommented(project: Project) -> None:
    body = TEMPLATE.replace("version = 1\n", "")
    assert project.write(body).actions == {}
    example = body[body.index("# [actions.migrate]") :]
    lines = [line.removeprefix("#").removeprefix(" ") for line in example.splitlines()]
    text = "\n".join(line for line in lines if not line.startswith("Checks to run"))
    config = project.write(text)
    assert config.actions["migrate"].undoable and config.done_checks
