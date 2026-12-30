"""The shop's database."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect("data/shop.db")) as db, db:
        yield db
