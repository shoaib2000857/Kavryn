"""Mark memberships that have lapsed as inactive."""

import sqlite3
from datetime import date, timedelta
from typing import Any


def run(db: sqlite3.Connection, settings: dict[str, Any]) -> str:
    as_of = date.fromisoformat(settings["as_of"])
    oldest = as_of - timedelta(days=settings["after_days"])
    changed = db.execute(
        "UPDATE memberships SET active = 0 WHERE active = 1 AND last_paid < ?",
        (oldest.isoformat(),),
    )
    return f"Marked {changed.rowcount} memberships inactive."
