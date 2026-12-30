"""Run one of this project's jobs. The jobs are listed in jobs.json beside this file."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> int:
    jobs = json.loads(Path(__file__).with_name("jobs.json").read_text(encoding="utf-8"))
    if len(sys.argv) != 2 or sys.argv[1] not in jobs:
        print("usage: runjob JOB\njobs: " + ", ".join(jobs))
        return 0 if sys.argv[1:] in (["--help"], ["-h"]) else 2
    job, data = jobs[sys.argv[1]], Path("data")
    if not data.is_dir():
        print("run this from the project folder")
        return 2
    with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
        saved = Path(folder) / "data"
        shutil.copytree(data, saved)
        print("saved   data", flush=True)
        for step in ("run", "check"):
            done = subprocess.run([sys.executable, *job[step]], capture_output=True, text=True)
            said = (done.stdout + done.stderr).strip()
            print(f"{step:<7} exit {done.returncode}{': ' + said if said else ''}", flush=True)
            if done.returncode:
                shutil.copytree(saved, data, dirs_exist_ok=True)
                print("undone  every change to data was put back\nFAILED")
                return 1
    print("FINISHED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
