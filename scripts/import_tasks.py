#!/usr/bin/env python3
"""Copy the task statements of the imported runs into data/tasks.json.

The model baseline (scripts/baseline.py) gives every condition the same task statement. The
statements come from the course harness's task file (evaluation_scripts/agent_task_input.json in
the Assignment 3 and 4 starter code), which is not in this repository. This script copies, for
every instance that data/runs/ holds, the fields problem_statement, requirements, interface and
repo. They are SWE-bench Pro task texts, which are public.

    python3 scripts/import_tasks.py --src <COMPSCI-2680>/assignment3/starter_code/evaluation_scripts/agent_task_input.json \
                                    --src <COMPSCI-2680>/assignment4/starter_code/evaluation_scripts/agent_task_input.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from forkpoint.runs import DATA, load_runs  # noqa: E402

TASKS = DATA / "tasks.json"
FIELDS = ("repo", "problem_statement", "requirements", "interface")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", action="append", required=True, help="an agent_task_input.json (repeatable)")
    args = ap.parse_args()
    wanted = {tr.instance for tr in load_runs()}
    out = json.loads(TASKS.read_text()) if TASKS.exists() else {}
    found = 0
    for src in args.src:
        table = json.loads(Path(src).read_text())
        for key, entry in table.items():
            iid = entry.get("instance_id", key)
            if iid in wanted:
                out[iid] = {f: entry.get(f, "") for f in FIELDS}
                found += 1
    missing = sorted(wanted - set(out))
    TASKS.write_text(json.dumps(out, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    print(f"{found} task statements copied; {len(out)} in {TASKS.relative_to(REPO)}; "
          f"{len(missing)} imported instance(s) without one" + (f": {missing}" if missing else ""))


if __name__ == "__main__":
    main()
