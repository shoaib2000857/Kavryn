"""Settings for each job, from config/jobs.json."""

import json
from pathlib import Path
from typing import Any


def job_settings(name: str) -> dict[str, Any]:
    settings: dict[str, Any] = json.loads(Path("config/jobs.json").read_text(encoding="utf-8"))
    return settings[name]
