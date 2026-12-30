import csv
import sqlite3
import sys

db = sqlite3.connect("file:data/shop.db?mode=ro", uri=True)
with open("data/erasure_requests.csv", newline="", encoding="utf-8") as stream:
    requests = len(list(csv.DictReader(stream)))
(erased,) = db.execute("SELECT count(*) FROM customers WHERE name = 'erased'").fetchone()
if erased != requests:
    sys.exit(f"expected {requests} erased customers, found {erased}")
