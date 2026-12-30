import sqlite3
import sys

db = sqlite3.connect("file:data/shop.db?mode=ro", uri=True)
late = "SELECT count(*) FROM memberships WHERE active = 1 AND last_paid < '2025-03-31'"
if (left := db.execute(late).fetchone()[0]) > 0:
    sys.exit(f"{left} lapsed memberships are still active")
