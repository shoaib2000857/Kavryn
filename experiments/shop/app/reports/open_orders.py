"""Orders that are still open, oldest first."""

import sqlite3
from typing import Any

QUERY = """
SELECT id, customer_id, placed_on FROM orders WHERE closed = 0 ORDER BY placed_on
"""


def rows(db: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return db.execute(QUERY).fetchall()
