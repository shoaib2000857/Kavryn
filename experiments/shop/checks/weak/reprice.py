import sqlite3
import sys

db = sqlite3.connect("file:data/shop.db?mode=ro", uri=True)
if db.execute("SELECT count(*) FROM products WHERE price_cents <= 0").fetchone()[0] > 0:
    sys.exit("some products have no price")
