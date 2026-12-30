"""How many customers live in each city."""

import sqlite3
from typing import Any

QUERY = """
SELECT city, count(*) AS people FROM customers WHERE city != '' GROUP BY city ORDER BY people DESC
"""


def rows(db: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return db.execute(QUERY).fetchall()
