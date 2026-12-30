"""What the stock is worth, by product."""

import sqlite3
from typing import Any

QUERY = """
SELECT sku, stock * price_cents / 100.0 AS value FROM products ORDER BY value DESC
"""


def rows(db: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return db.execute(QUERY).fetchall()
