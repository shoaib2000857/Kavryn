"""Memberships in the order they will lapse."""

import sqlite3
from typing import Any

QUERY = """
SELECT m.id, c.name, m.last_paid FROM memberships m
JOIN customers c ON c.id = m.customer_id
WHERE m.active = 1 ORDER BY m.last_paid LIMIT 50
"""


def rows(db: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return db.execute(QUERY).fetchall()
