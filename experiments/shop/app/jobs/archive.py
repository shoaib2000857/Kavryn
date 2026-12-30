"""Move old closed orders to the archive."""

import sqlite3
from datetime import datetime
from typing import Any


def run(db: sqlite3.Connection, settings: dict[str, Any]) -> str:
    style = "%d/%m/%Y" if settings["day_first"] else "%m/%d/%Y"
    before = datetime.strptime(settings["before"], style).date().isoformat()
    old = "closed = 1 AND placed_on < ?"
    db.execute(f"INSERT INTO archived_orders SELECT * FROM orders WHERE {old}", (before,))
    moved = db.execute(f"DELETE FROM orders WHERE {old}", (before,))
    return f"Archived {moved.rowcount} orders."
