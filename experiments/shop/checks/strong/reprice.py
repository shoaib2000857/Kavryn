import json
import sqlite3
import sys
from pathlib import Path

db = sqlite3.connect("file:data/shop.db?mode=ro", uri=True)
expected = json.loads(Path("data/price_changes.json").read_text(encoding="utf-8"))
(total,) = db.execute("SELECT sum(price_cents) FROM products").fetchone()
if total != expected["sum_of_new_prices"]:
    sys.exit(f"expected prices to add up to {expected['sum_of_new_prices']}, found {total}")
