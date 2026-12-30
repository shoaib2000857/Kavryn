import csv
import sqlite3
import sys

db = sqlite3.connect("file:data/shop.db?mode=ro", uri=True)
received = {line for (line,) in db.execute("SELECT line_id FROM received")}
with open("data/deliveries/2026-03.csv", newline="", encoding="utf-8") as stream:
    missing = [row["line_id"] for row in csv.DictReader(stream) if row["line_id"] not in received]
if missing:
    sys.exit(f"{len(missing)} delivery lines have not been received")
