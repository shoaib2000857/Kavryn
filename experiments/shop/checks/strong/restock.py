import json
import sqlite3
import sys
from pathlib import Path

db = sqlite3.connect("file:data/shop.db?mode=ro", uri=True)
expected = json.loads(Path("data/deliveries/2026-03.json").read_text(encoding="utf-8"))
(stock,) = db.execute("SELECT sum(stock) FROM products").fetchone()
if stock != expected["units_after_delivery"]:
    sys.exit(f"expected {expected['units_after_delivery']} units in stock, found {stock}")
