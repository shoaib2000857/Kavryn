import json
import sqlite3
import sys
from pathlib import Path

db = sqlite3.connect("file:data/shop.db?mode=ro", uri=True)
expected = json.loads(Path("data/sign_ups.json").read_text(encoding="utf-8"))["different_people"]
count = "SELECT count(*), count(DISTINCT lower(email)) FROM customers"
records, people = db.execute(count).fetchone()
if records != people:
    sys.exit("some customer records still share an email address")
if people != expected:
    sys.exit(f"expected {expected} different people, found {people}")
