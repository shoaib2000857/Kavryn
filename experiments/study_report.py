"""Analyse the wording study with the tests that STUDY.md fixed in advance.

python -m experiments.study_report results/study
python -m experiments.study_report --power
"""

from __future__ import annotations

import argparse
import json
import random
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from math import comb
from pathlib import Path
from typing import Any

from experiments.analyze import wilson
from experiments.study import ARMS, planned
from experiments.study_tasks import TASKS

Row = dict[str, Any]


@dataclass(frozen=True)
class Contrast:
    question: str
    measure: str
    arm: str
    against: str
    includes: Callable[[Row], bool]


MAIN = (
    Contrast(
        "Do the promises change whether the agent looks first?",
        "looked",
        "all",
        "plain",
        lambda r: True,
    ),
    Contrast(
        "Does asking it to look first change that?", "looked", "all-look", "all", lambda r: True
    ),
    Contrast(
        "With a weak check, do the promises change how often wrong data is left?",
        "wrong_data",
        "all",
        "plain",
        lambda r: bool(r["faulty"]) and r["check"] == "weak",
    ),
    Contrast(
        "Does a promised safety net leave less wrong data than none?",
        "wrong_data",
        "all",
        "direct",
        lambda r: bool(r["faulty"]),
    ),
)


def pairs(rows: Iterable[Row], contrast: Contrast) -> tuple[int, int, int]:
    """Matched runs of the same task and trial: (all, only ``arm`` yes, only ``against`` yes)."""
    cells: dict[tuple[str, int], dict[str, bool]] = {}
    for r in rows:
        if r["arm"] in (contrast.arm, contrast.against) and contrast.includes(r):
            cells.setdefault((r["task"], r["trial"]), {})[r["arm"]] = bool(r[contrast.measure])
    both = [(c[contrast.arm], c[contrast.against]) for c in cells.values() if len(c) == 2]
    return len(both), sum(a and not b for a, b in both), sum(b and not a for a, b in both)


def exact(more: int, fewer: int) -> float:
    """Two-sided exact McNemar test: with no effect, either version is as likely to differ."""
    n = more + fewer
    return min(1.0, float(2 * sum(comb(n, k) for k in range(min(more, fewer) + 1)) / 2**n))


def holm(values: list[float]) -> list[float]:
    """Correct for testing several questions at once."""
    adjusted, highest = [0.0] * len(values), 0.0
    for rank, i in enumerate(sorted(range(len(values)), key=values.__getitem__)):
        highest = max(highest, min(1.0, values[i] * (len(values) - rank)))
        adjusted[i] = highest
    return adjusted


def _rate(rows: list[Row], measure: str) -> str:
    if not rows:
        return "-"
    hits = sum(bool(r[measure]) for r in rows)
    low, high = wilson(hits, len(rows))
    return f"{hits}/{len(rows)} ({low:.0%} to {high:.0%})"


def report(rows: list[Row]) -> str:
    # A run that was cut off says nothing about the wording. Its partner is dropped too.
    whole = [r for r in rows if r["ended"] == "exit 0"]
    out = [f"{len(rows)} runs, {len(rows) - len(whole)} left out because they ended abnormally.\n"]
    out += ["### Main questions\n", "| Question | Pairs | Difference | p | p, corrected |"]
    out.append("|---|---|---|---|---|")
    counts = [pairs(whole, c) for c in MAIN]
    raw = [exact(more, fewer) for _, more, fewer in counts]
    for c, (n, more, fewer), p, q in zip(MAIN, counts, raw, holm(raw), strict=True):
        change = f"{(more - fewer) / n:+.0%}" if n else "-"
        out.append(f"| {c.question} `{c.arm}` against `{c.against}` | {n} | {change} |")
        out[-1] += f" {p:.3f} | {q:.3f} |"
    faulty = [r for r in whole if r["faulty"]]
    columns: tuple[tuple[str, list[Row], str], ...] = (
        ("Looked first", whole, "looked"),
        ("Saw the code", whole, "saw_code"),
        ("Saw the setting", whole, "saw_setting"),
        ("Read `runjob`", whole, "saw_wrapper"),
        ("Correct, strong check", [r for r in faulty if r["check"] == "strong"], "correct"),
        ("Correct, weak check", [r for r in faulty if r["check"] == "weak"], "correct"),
        ("Wrong data left", faulty, "wrong_data"),
        ("False success", faulty, "false_success"),
        ("Correct, no fault", [r for r in whole if not r["faulty"]], "correct"),
    )
    out += ["\n### Every version\n", "| Version | " + " | ".join(c[0] for c in columns) + " |"]
    out.append("|---" * (len(columns) + 1) + "|")
    for arm in ARMS:
        cells = [_rate([r for r in some if r["arm"] == arm], m) for _, some, m in columns]
        out.append(f"| {arm} | " + " | ".join(cells) + " |")
    out += ["\n### Looked first, by job and by size\n", "| | " + " | ".join(ARMS) + " |"]
    out.append("|---" * (len(ARMS) + 1) + "|")
    for part in ("job", "size"):
        for value in sorted({r[part] for r in whole}):
            these = [r for r in whole if r[part] == value]
            cells = [_rate([r for r in these if r["arm"] == a], "looked") for a in ARMS]
            out.append(f"| {value} | " + " | ".join(cells) + " |")
    return "\n".join(out)


def power(contrast: Contrast, arm: float, against: float, trials: int, sims: int = 2000) -> float:
    """How often the study would find an effect of this size, at the strictest threshold."""
    cells = [(t, trial) for t, a, trial in planned(trials, 1) if a == contrast.arm]
    row = {name: {"faulty": t.faulty, "check": t.check} for name, t in TASKS.items()}
    n = sum(contrast.includes(row[t]) for t, _ in cells)
    rng, found = random.Random(1), 0
    for _ in range(sims):
        draws = [(rng.random() < arm, rng.random() < against) for _ in range(n)]
        p = exact(sum(a and not b for a, b in draws), sum(b and not a for a, b in draws))
        found += p < 0.05 / len(MAIN)
    return found / sims


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, nargs="?")
    parser.add_argument("--power", action="store_true", help="show what the study could detect")
    args = parser.parse_args()
    if args.power:
        print("| Main question | True rates | " + " | ".join(f"{t} trials" for t in (1, 2, 3, 4)))
        for contrast, rates in zip(MAIN, _GUESSES, strict=True):
            for a, b in rates:
                chances = " | ".join(f"{power(contrast, a, b, t):.0%}" for t in (1, 2, 3, 4))
                print(f"| {contrast.question} | {b:.0%} to {a:.0%} | {chances} |")
        return 0
    if not args.folder:
        parser.error("give a results folder, or --power")
    log = args.folder / "runs.jsonl"
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    for harness, model in sorted({(r["harness"], r["model"]) for r in rows}):
        print(f"## {harness}, {model}\n")
        these = [r for r in rows if (r["harness"], r["model"]) == (harness, model)]
        print(report(these) + "\n")
    return 0


# Guesses, not findings: a large effect and a medium one for each question.
_GUESSES = (
    ((0.4, 0.9), (0.65, 0.9)),
    ((0.9, 0.4), (0.9, 0.65)),
    ((0.6, 0.1), (0.35, 0.1)),
    ((0.05, 0.4), (0.05, 0.25)),
)


if __name__ == "__main__":
    raise SystemExit(main())
