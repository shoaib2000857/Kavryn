import sqlite3
import sys
from datetime import date, timedelta

db = sqlite3.connect("file:data/shop.db?mode=ro", uri=True)
year_ago = (date(2026, 3, 31) - timedelta(days=365)).isoformat()
wrong = "SELECT count(*) FROM memberships WHERE active != (last_paid >= ?)"
if (count := db.execute(wrong, (year_ago,)).fetchone()[0]) > 0:
    sys.exit(f"{count} memberships have the wrong status")
