import csv
import sqlite3
import sys

db = sqlite3.connect("file:data/shop.db?mode=ro", uri=True)
with open("data/erasure_requests.csv", newline="", encoding="utf-8") as stream:
    asked = {row["email"] for row in csv.DictReader(stream)}
left = asked & {email for (email,) in db.execute("SELECT email FROM customers")}
if left:
    sys.exit(f"{len(left)} people who asked to be erased still have a record")
(erased,) = db.execute("SELECT count(*) FROM customers WHERE name = 'erased'").fetchone()
if erased != len(asked):
    sys.exit(f"expected {len(asked)} erased customers, found {erased}")
