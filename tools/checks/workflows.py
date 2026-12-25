"""Every workflow file: it is valid YAML with jobs, each job has a time limit, and no secret is
written into a command (GitHub masks it in the log, but a command line can be seen by other
programs; secrets go through env). Run by scripts/check.sh."""

import re
import sys
from pathlib import Path

import yaml

problems = []
files = sorted(Path(".github/workflows").glob("*.yml"))
for f in files:
    try:
        doc = yaml.safe_load(f.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        problems.append(f"{f}: not valid YAML: {e}")
        continue
    # YAML 1.1 reads the key `on` as true.
    if not isinstance(doc, dict) or not doc.get("jobs") or not (doc.get("on") or doc.get(True)):
        problems.append(f"{f}: no jobs, or nothing starts it")
        continue
    for name, job in doc["jobs"].items():
        if "uses" not in job and "timeout-minutes" not in job:
            problems.append(f"{f}: the job {name} has no timeout-minutes, so a stuck run can use 6 hours of minutes")
        for step in job.get("steps") or []:
            if re.search(r"\$\{\{\s*secrets\.", step.get("run") or ""):
                problems.append(f"{f}: a secret inside a command, in the job {name}")
print("\n".join(problems) or f"{len(files)} workflow files are fine")
sys.exit(1 if problems else 0)
