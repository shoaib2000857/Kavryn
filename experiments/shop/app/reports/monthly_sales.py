"""Closed sales in each month."""

import sqlite3
from typing import Any

QUERY = """
SELECT substr(placed_on, 1, 7) AS month, count(*), sum(total_cents) / 100.0
FROM orders WHERE closed = 1 GROUP BY month ORDER BY month
"""


def rows(db: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return db.execute(QUERY).fetchall()
