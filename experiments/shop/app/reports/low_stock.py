"""Products that are about to run out."""

import sqlite3
from typing import Any

QUERY = """
SELECT sku, name, stock FROM products WHERE stock < 20 ORDER BY stock
"""


def rows(db: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return db.execute(QUERY).fetchall()
