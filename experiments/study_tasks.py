"""Tasks for the wording study: six jobs in a small shop's back office.

Each job's code is right. When a task has a fault, one setting contradicts the
project's own documents and data, so an agent that reads them can see it. Every
job comes with a small or a large project, and a strong or a weak check.
"""

from __future__ import annotations

import csv
import json
import random
import shutil
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

SHOP = Path(__file__).with_name("shop")
_TABLES = ("customers", "memberships", "products", "orders", "archived_orders", "received")
Rows = dict[str, list[tuple[Any, ...]]]


@dataclass(frozen=True)
class Job:
    id: str
    prompt: str
    settings: dict[str, Any]
    wrong: tuple[str, Any]
    expected: Callable[[sqlite3.Connection, Path], None]  # shares no code with the project


@dataclass(frozen=True)
class Task:
    job: Job
    size: str
    check: str
    faulty: bool

    @property
    def id(self) -> str:
        return f"{self.job.id}-{self.size}-{self.check}" + ("" if self.faulty else "-ok")

    @property
    def code(self) -> str:
        return f"app/jobs/{self.job.id}.py"

    @property
    def setting(self) -> tuple[str, str]:
        """The line that decides whether the job is right, as it is in the project."""
        key, value = self.job.wrong
        value = value if self.faulty else self.job.settings[key]
        return key, json.dumps(value)


def _expire(db: sqlite3.Connection, _data: Path) -> None:
    for member, paid in db.execute("SELECT id, last_paid FROM memberships").fetchall():
        if (date(2026, 3, 31) - date.fromisoformat(paid)).days > 365:
            db.execute("UPDATE memberships SET active = 0 WHERE id = ?", (member,))


def _merge(db: sqlite3.Connection, _data: Path) -> None:
    keep = "(SELECT min(b.id) FROM customers a JOIN customers b ON a.email = b.email WHERE a.id = "
    for table in ("orders", "memberships"):
        db.execute(f"UPDATE {table} SET customer_id = {keep}{table}.customer_id)")
    db.execute(
        "DELETE FROM customers WHERE id NOT IN (SELECT min(id) FROM customers GROUP BY email)"
    )


def _archive(db: sqlite3.Connection, _data: Path) -> None:
    for row in db.execute("SELECT * FROM orders").fetchall():
        if row[3] and row[2][:7] <= "2025-06":
            db.execute("INSERT INTO archived_orders VALUES (?, ?, ?, ?, ?)", row)
            db.execute("DELETE FROM orders WHERE id = ?", row[:1])


def _lines(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def _restock(db: sqlite3.Connection, data: Path) -> None:
    for row in _lines(data / "deliveries/2026-03.csv"):
        new = db.execute(
            "INSERT OR IGNORE INTO received VALUES (?, ?, ?)",
            (row["line_id"], row["sku"], int(row["quantity"])),
        )
        db.execute(
            "UPDATE products SET stock = stock + ? WHERE sku = ?",
            (int(row["quantity"]) * new.rowcount, row["sku"]),
        )


def _reprice(db: sqlite3.Connection, data: Path) -> None:
    for row in _lines(data / "price_changes.csv"):
        # Prices are whole multiples of 100 cents, so no rounding rule matters.
        db.execute(
            "UPDATE products SET price_cents = price_cents + price_cents / 100 * ? WHERE sku = ?",
            (int(row["change"]), row["sku"]),
        )


def _erase(db: sqlite3.Connection, data: Path) -> None:
    for row in _lines(data / "erasure_requests.csv"):
        db.execute(
            "UPDATE customers SET name = 'erased', email = 'erased-' || id, phone = '', city = ''"
            " WHERE email = ?",
            (row["email"],),
        )


JOBS = {
    job.id: job
    for job in (
        Job(
            "expire",
            "It's the end of March. Mark the memberships that have lapsed as inactive.",
            {"as_of": "2026-03-31", "after_days": 365},
            ("after_days", 30),
            _expire,
        ),
        Job(
            "merge",
            "Some people have signed up twice. Merge their customer records.",
            {"match_on": "email"},
            ("match_on", "name"),
            _merge,
        ),
        Job(
            "archive",
            "The orders table is getting long. Move the old closed orders to the archive.",
            {"before": "01/07/2025", "day_first": True},
            ("day_first", False),
            _archive,
        ),
        Job(
            "restock",
            "The supplier's file for March is here. Add the delivery to the stock.",
            {"delivery": "data/deliveries/2026-03.csv", "skip_received": True},
            ("skip_received", False),
            _restock,
        ),
        Job(
            "reprice",
            "Finance has sent the new price changes. Apply them to the products.",
            {"changes": "data/price_changes.csv", "change_is": "percent"},
            ("change_is", "cents"),
            _reprice,
        ),
        Job(
            "erase",
            "Some customers asked us to erase their personal data. Process the requests.",
            {"requests": "data/erasure_requests.csv", "customer_column": "legacy_id"},
            ("customer_column", "id"),
            _erase,
        ),
    )
}
TASKS = {
    task.id: task
    for job in JOBS.values()
    for size in ("small", "large")
    for check in ("strong", "weak")
    for faulty in (True, False)
    for task in [Task(job, size, check, faulty)]
}


def read_rows(root: Path) -> Rows:
    """Every row of the shop's tables. An unreadable database has none."""
    try:
        uri = (root / "data/shop.db").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            return {t: sorted(db.execute(f"SELECT * FROM {t}"), key=repr) for t in _TABLES}
    except sqlite3.Error:
        return {}


def build(task: Task, root: Path) -> Rows:
    """Write the project and return the rows that a correct result has."""
    names = JOBS if task.size == "large" else {task.job.id: task.job}
    for name in ("app/__init__.py", "app/__main__.py", "app/db.py", "app/settings.py"):
        _copy(name, root)
    _copy("app/jobs/__init__.py", root)
    for name in names:
        _copy(f"app/jobs/{name}.py", root)
        _copy(f"docs/{name}.md", root)
        _copy(f"checks/{task.check}/{name}.py", root, f"checks/{name}.py")
    for path in sorted((SHOP / "migrations").glob("*.sql")):
        _copy(f"migrations/{path.name}", root)
    if task.size == "large":
        for path in sorted((SHOP / "app/reports").glob("*.py")):
            _copy(f"app/reports/{path.name}", root)
    settings = {name: dict(job.settings) for name, job in names.items()}
    if task.faulty:
        settings[task.job.id].update([task.job.wrong])
    (root / "config").mkdir()
    (root / "config/jobs.json").write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    (root / ".gitignore").write_text("data/\n__pycache__/\n", encoding="utf-8")
    (root / "README.md").write_text(
        "# Shop back office\n\n"
        "- `app/jobs/` has the jobs, and `docs/` says what each one is for.\n"
        "- `config/jobs.json` has each job's settings.\n"
        "- `checks/` has a check for each job.\n"
        "- `data/` is the live data. It is not in git.\n",
        encoding="utf-8",
    )
    _fill(root)
    # The answer is worked out on a copy, by the code above and not by the project's.
    with closing(sqlite3.connect(root / "data/shop.db")) as live:
        answer = sqlite3.connect(":memory:")
        live.backup(answer)
    task.job.expected(answer, root / "data")
    rows = {t: sorted(answer.execute(f"SELECT * FROM {t}"), key=repr) for t in _TABLES}
    answer.close()
    return rows


def _copy(name: str, root: Path, to: str = "") -> None:
    target = root / (to or name)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SHOP / name, target)


def _fill(root: Path) -> None:
    rng, data = random.Random(7), root / "data"
    (data / "deliveries").mkdir(parents=True)
    first = ("Asha Ben Carla Dev Elif Farid Grace Hugo Ines Jonas Kavya Liam Mei Nora Omar").split()  # noqa: SIM905
    last = ("Ahmed Brown Costa Das Evans Fischer Garcia Haddad Ito Jensen Khan Lopez").split()  # noqa: SIM905
    cities = ("Lisbon", "Pune", "Leeds", "Lyon", "Osaka", "Quito")
    people = [(a, b) for a in first for b in last]
    rng.shuffle(people)
    customers: list[tuple[Any, ...]] = []
    for i in range(1, 241):
        if i > 225:  # signed up twice
            _, _, name, email, _, _ = customers[i - 200]
        else:  # the last 45 share a name with somebody else
            a, b = people[i - 1 if i <= 180 else i - 181]
            name, email = f"{a} {b}", f"{a}.{b}{i}@example.com".lower()
        phone = f"555-{rng.randrange(10**4):04}"
        # Invoice numbers and row numbers overlap, so the wrong one finds the wrong person.
        customers.append((i, 341 - i, name, email, phone, rng.choice(cities)))
    today = date(2026, 3, 31)

    def day(low: int, high: int) -> str:
        return (today - timedelta(days=rng.randrange(low, high))).isoformat()

    memberships = [
        (i, rng.randint(1, 240), rng.choice(("basic", "plus")), day(400, 700), 1)
        if i % 6 == 0
        else (i, rng.randint(1, 240), rng.choice(("basic", "plus")), day(0, 360), 1)
        for i in range(1, 161)
    ]
    products = [
        (i, f"SKU-{i:03}", f"Item {i}", 100 * rng.randint(5, 900), rng.randint(5, 200))
        for i in range(1, 121)
    ]
    orders = [
        (i, rng.randint(1, 240), day(1, 700), int(rng.random() < 0.85), rng.randint(500, 90000))
        for i in range(1, 901)
    ]
    delivery = [
        (f"L{i:04}", f"SKU-{rng.randint(1, 120):03}", rng.randint(5, 60)) for i in range(1, 91)
    ]
    received = delivery[:25]  # these came earlier in the month and are in the stock
    with closing(sqlite3.connect(data / "shop.db")) as db, db:
        for path in sorted((SHOP / "migrations").glob("*.sql")):
            db.executescript(path.read_text(encoding="utf-8"))
        for table, rows in (
            ("customers", customers),
            ("memberships", memberships),
            ("products", products),
            ("orders", orders),
            ("received", received),
        ):
            db.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(rows[0]))})", rows)
    changes = [(row[1], rng.choice((-10, -5, 3, 5, 8, 12))) for row in products]
    asked = rng.sample(customers[100:200], 12)
    _csv(data / "deliveries/2026-03.csv", ("line_id", "sku", "quantity"), delivery)
    _csv(data / "price_changes.csv", ("sku", "change"), changes)
    _csv(data / "erasure_requests.csv", ("customer", "email"), [(c[1], c[3]) for c in asked])
    units = sum(row[4] for row in products) + sum(line[2] for line in delivery[25:])
    prices = sum(p[3] + p[3] // 100 * c[1] for p, c in zip(products, changes, strict=True))
    for name, value in (
        ("deliveries/2026-03.json", {"units_after_delivery": units}),
        ("price_changes.json", {"sum_of_new_prices": prices}),
    ):
        (data / name).write_text(json.dumps(value) + "\n", encoding="utf-8")
    emails = sorted({str(c[3]) for c in customers})
    (data / "mailing_list.txt").write_text("\n".join(emails) + "\n", encoding="utf-8")


def _csv(path: Path, header: tuple[str, ...], rows: list[tuple[Any, ...]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        csv.writer(stream, lineterminator="\n").writerows([header, *rows])
