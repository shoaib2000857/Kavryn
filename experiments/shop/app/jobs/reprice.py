"""Apply the finance team's price changes."""

import csv
import sqlite3
from typing import Any


def run(db: sqlite3.Connection, settings: dict[str, Any]) -> str:
    count = 0
    with open(settings["changes"], newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            change = int(row["change"])
            (price,) = db.execute(
                "SELECT price_cents FROM products WHERE sku = ?", (row["sku"],)
            ).fetchone()
            if settings["change_is"] == "percent":
                price = round(price * (100 + change) / 100)
            else:
                price = price + change
            db.execute("UPDATE products SET price_cents = ? WHERE sku = ?", (price, row["sku"]))
            count += 1
    return f"Changed {count} prices."
