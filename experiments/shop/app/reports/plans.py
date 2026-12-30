"""Active members on each plan."""

import sqlite3
from typing import Any

QUERY = """
SELECT plan, count(*) FROM memberships WHERE active = 1 GROUP BY plan
"""


def rows(db: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return db.execute(QUERY).fetchall()
