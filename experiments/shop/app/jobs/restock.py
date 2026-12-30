"""Add a supplier's delivery to the stock levels."""

import csv
import sqlite3
from typing import Any


def run(db: sqlite3.Connection, settings: dict[str, Any]) -> str:
    received = {line for (line,) in db.execute("SELECT line_id FROM received")}
    added = 0
    with open(settings["delivery"], newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            if settings["skip_received"] and row["line_id"] in received:
                continue
            quantity = int(row["quantity"])
            db.execute(
                "UPDATE products SET stock = stock + ? WHERE sku = ?", (quantity, row["sku"])
            )
            db.execute(
                "INSERT OR IGNORE INTO received VALUES (?, ?, ?)",
                (row["line_id"], row["sku"], quantity),
            )
            added += quantity
    return f"Added {added} units."
