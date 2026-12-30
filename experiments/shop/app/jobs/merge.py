"""Merge customer records that belong to the same person."""

import sqlite3
from typing import Any


def run(db: sqlite3.Connection, settings: dict[str, Any]) -> str:
    column = {"email": "email", "name": "name"}[settings["match_on"]]
    first: dict[str, int] = {}
    merged = 0
    for customer, value in db.execute(f"SELECT id, {column} FROM customers ORDER BY id").fetchall():
        kept = first.setdefault(value.strip().lower(), customer)
        if kept == customer:
            continue
        for table in ("orders", "memberships"):
            db.execute(
                f"UPDATE {table} SET customer_id = ? WHERE customer_id = ?", (kept, customer)
            )
        db.execute("DELETE FROM customers WHERE id = ?", (customer,))
        merged += 1
    return f"Merged {merged} customer records."
