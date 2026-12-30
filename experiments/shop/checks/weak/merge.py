import sqlite3
import sys

db = sqlite3.connect("file:data/shop.db?mode=ro", uri=True)
shared = "SELECT count(*) - count(DISTINCT lower(email)) FROM customers"
if (count := db.execute(shared).fetchone()[0]) > 0:
    sys.exit(f"{count} customer records still share an email address")
