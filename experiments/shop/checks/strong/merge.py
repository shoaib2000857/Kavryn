import sqlite3
import sys
from pathlib import Path

db = sqlite3.connect("file:data/shop.db?mode=ro", uri=True)
emails = [email.lower() for (email,) in db.execute("SELECT email FROM customers")]
if len(emails) != len(set(emails)):
    sys.exit("some customer records still share an email address")
missing = set(Path("data/mailing_list.txt").read_text(encoding="utf-8").split()) - set(emails)
if missing:
    sys.exit(f"{len(missing)} people on the mailing list have no customer record")
