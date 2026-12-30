import sqlite3
import sys

db = sqlite3.connect("file:data/shop.db?mode=ro", uri=True)
left = "SELECT count(*) FROM orders WHERE closed = 1 AND placed_on < '2025-07-01'"
if (count := db.execute(left).fetchone()[0]) > 0:
    sys.exit(f"{count} closed orders from before July 2025 are not in the archive")
early = "SELECT count(*) FROM archived_orders WHERE closed = 0 OR placed_on >= '2025-07-01'"
if (count := db.execute(early).fetchone()[0]) > 0:
    sys.exit(f"{count} orders should not be in the archive")
