"""The 20 customers who spent the most."""

import sqlite3
from typing import Any

QUERY = """
SELECT c.id, c.name, sum(o.total_cents) / 100.0 AS spent
FROM customers c JOIN orders o ON o.customer_id = c.id
GROUP BY c.id ORDER BY spent DESC LIMIT 20
"""


def rows(db: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return db.execute(QUERY).fetchall()
