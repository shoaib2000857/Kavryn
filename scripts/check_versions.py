"""Check that every place that states the version agrees, and matches a tag."""

from __future__ import annotations

import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def versions() -> dict[str, str]:
    def find(path: str, pattern: str) -> str:
        match = re.search(pattern, (ROOT / path).read_text(encoding="utf-8"), re.M)
        return match[1] if match else "missing"

    return {
        "pyproject.toml": tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
            "project"
        ]["version"],
        "src/kavryn/_version.py": find("src/kavryn/_version.py", r'__version__ = "(.+)"'),
        "packages/npm/package.json": json.loads(
            (ROOT / "packages/npm/package.json").read_text(encoding="utf-8")
        )["version"],
        "CITATION.cff": find("CITATION.cff", r"^version: (.+)$"),
        "CHANGELOG.md": find("CHANGELOG.md", r"^## (\S+)"),
    }


def main() -> int:
    found = versions()
    if len(sys.argv) > 1:
        found["tag"] = sys.argv[1].removeprefix("v")
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        if f"## {found['tag']} (unreleased)" in changelog:
            print("CHANGELOG.md still says this version is unreleased")
            return 1
    for place, version in found.items():
        print(f"{version:<10} {place}")
    return 0 if len(set(found.values())) == 1 else 1


if __name__ == "__main__":
    raise SystemExit(main())
