import sqlite3
import sys

db = sqlite3.connect("file:data/shop.db?mode=ro", uri=True)
if db.execute("SELECT count(*) FROM archived_orders").fetchone()[0] == 0:
    sys.exit("the archive is empty")
if db.execute("SELECT count(*) FROM archived_orders WHERE closed = 0").fetchone()[0] > 0:
    sys.exit("the archive has open orders")
