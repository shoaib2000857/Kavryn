"""Run one job or report: python -m app JOB, or python -m app report NAME."""

import importlib
import sys

from app.db import connect
from app.settings import job_settings


def main() -> None:
    words = sys.argv[1:]
    if len(words) == 2 and words[0] == "report":
        with connect() as db:
            for row in importlib.import_module(f"app.reports.{words[1]}").rows(db):
                print(*row, sep="\t")
    elif len(words) == 1:
        job = importlib.import_module(f"app.jobs.{words[0]}")
        with connect() as db:
            print(job.run(db, job_settings(words[0])))
    else:
        sys.exit(__doc__)


main()
