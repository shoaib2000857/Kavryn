from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

import kavryn
from kavryn.sdk import ActionContext


class Contacts:
    def __init__(self) -> None:
        self.email = "old"

    def action(self, root: Path, body: Any, **options: Any) -> Any:
        settings: dict[str, Any] = {
            "target": "crm:contacts",
            "root": root,
            "capture": lambda ctx: self.email,
            "check": lambda ctx: self.email == ctx.args["email"],
            "undo": lambda ctx: setattr(self, "email", ctx.before),
            "undo_check": lambda ctx: self.email == ctx.before,
            "name": "update",
            **options,
        }
        return kavryn.action(**settings)(body)


@pytest.fixture
def contacts() -> Contacts:
    return Contacts()


def test_verified_call_returns_the_value(contacts: Contacts, tmp_path: Path) -> None:
    def update(email: str) -> str:
        contacts.email = email
        return "id-1"

    assert contacts.action(tmp_path, update)("new") == "id-1"


def test_wrong_result_is_undone_and_original_error_is_chained(
    contacts: Contacts, tmp_path: Path
) -> None:
    def update(email: str) -> None:
        contacts.email = "half"
        raise RuntimeError("secret detail")

    with pytest.raises(kavryn.Undone) as caught:
        contacts.action(tmp_path, update)("new")
    assert contacts.email == "old"
    assert isinstance(caught.value.__cause__, RuntimeError)
    assert "secret detail" not in str(caught.value)


def test_overrun_is_uncertain_and_not_undone(contacts: Contacts, tmp_path: Path) -> None:
    def update(email: str) -> None:
        contacts.email = "half"
        time.sleep(3)

    with pytest.raises(kavryn.NeedsAttention):
        contacts.action(tmp_path, update, timeout="1s")("new")
    assert contacts.email == "half"


def test_check_must_return_true(contacts: Contacts, tmp_path: Path) -> None:
    def forgot(ctx: ActionContext) -> None:
        assert ctx.args

    with pytest.raises(kavryn.Undone, match="not True"):
        contacts.action(tmp_path, lambda email: None, check=forgot)("new")


def test_no_undo_waits_for_a_person(contacts: Contacts, tmp_path: Path) -> None:
    options = {"capture": None, "undo": None, "undo_check": None}
    with pytest.raises(kavryn.Blocked, match="kavryn approve"):
        contacts.action(tmp_path, lambda email: None, **options)("new")


def test_async_functions_are_refused(contacts: Contacts, tmp_path: Path) -> None:
    async def update(email: str) -> None: ...

    with pytest.raises(kavryn.ConfigError, match="async"):
        contacts.action(tmp_path, update)
