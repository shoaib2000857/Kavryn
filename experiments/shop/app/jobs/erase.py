"""Erase the personal data of customers who asked for it."""

import csv
import sqlite3
from typing import Any


def run(db: sqlite3.Connection, settings: dict[str, Any]) -> str:
    column = {"id": "id", "legacy_id": "legacy_id"}[settings["customer_column"]]
    erased = 0
    with open(settings["requests"], newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            changed = db.execute(
                "UPDATE customers SET name = 'erased', email = 'erased-' || id, phone = '', "
                f"city = '' WHERE {column} = ?",
                (int(row["customer"]),),
            )
            erased += changed.rowcount
    return f"Erased {erased} customers."
