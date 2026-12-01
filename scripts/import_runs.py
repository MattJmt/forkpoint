#!/usr/bin/env python3
"""Import harness runs from the course assignment layout into data/runs/<suite>/<run>/.

    python3 scripts/import_runs.py --suite a3 --src ~/COMPSCI-2680/assignment3/starter_code/local_runs
    python3 scripts/import_runs.py --suite a4 --src ~/COMPSCI-2680/assignment4/runs

For each run directory it reads:
  - the harness traces:     madsOpt_logs/<k>/run.jsonl (A3) or madsServe_logs/<k>/run.jsonl (A4)
  - the dispatcher log:     run_logs/sequence.log, run_logs.moved/sequence.log or run_all_stdout.log,
                            for the task -> instance mapping and every attempt's grading
  - the final outcomes:     run_all_results.md, or the "DONE, final" lines for a run that was stopped
  - the final patches:      model_patch_<k>.diff, or pro_eval*/<k>/replay/model.patch

A run is imported only if at least one task has a final outcome. Tasks that never finished keep
outcome null and take part in no pair.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import re
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

START = re.compile(r"^== task (\d+): \d+ — starting sandbox from \S+?:(instance_\S+)")
ATTEMPT = re.compile(r"^== task (\d+) attempt (\d+): (\d+)/(\d+) tests failing, (unresolved|RESOLVED)")
DONE = re.compile(r"^== task (\d+): DONE, final (\d+)/(\d+) tests failing")
RESULT_ROW = re.compile(r"^\|\s*(\d+)\s*\|\s*(PASS|FAIL)\s*\|\s*(\d+)/(\d+)\s*\|")


def dispatcher_log(run_dir: Path) -> Path | None:
    for rel in ("run_logs/sequence.log", "run_logs.moved/sequence.log", "run_all_stdout.log"):
        p = run_dir / rel
        if p.exists() and "starting sandbox" in p.read_text(errors="replace"):
            return p
    return None


def logs_dir(run_dir: Path) -> Path | None:
    for name in ("madsOpt_logs", "madsServe_logs"):
        if (run_dir / name).is_dir():
            return run_dir / name
    return None


def parse_run(run_dir: Path) -> dict | None:
    logs, seq = logs_dir(run_dir), dispatcher_log(run_dir)
    if logs is None or seq is None:
        return None
    tasks: dict[int, dict] = {}
    for line in seq.read_text(errors="replace").splitlines():
        if m := START.match(line):
            tasks.setdefault(int(m.group(1)), {"instance": m.group(2), "attempts": []})
        elif m := ATTEMPT.match(line):
            k = int(m.group(1))
            tasks.setdefault(k, {"instance": "?", "attempts": []})["attempts"].append(
                {"attempt": int(m.group(2)), "failing": int(m.group(3)), "total": int(m.group(4)),
                 "resolved": m.group(5) == "RESOLVED"})
        elif m := DONE.match(line):
            k, failing, total = int(m.group(1)), int(m.group(2)), int(m.group(3))
            t = tasks.setdefault(k, {"instance": "?", "attempts": []})
            t["done_final"] = (failing, total)
    results = run_dir / "run_all_results.md"
    final: dict[int, tuple[str, int, int]] = {}
    if results.exists():
        for line in results.read_text().splitlines():
            if m := RESULT_ROW.match(line):
                final[int(m.group(1))] = (m.group(2), int(m.group(3)), int(m.group(4)))
    for k, t in tasks.items():
        if k in final:
            t["outcome"], t["failing"], t["total"] = final[k]
            t["outcome_source"] = "run_all_results.md"
        elif "done_final" in t:
            failing, total = t["done_final"]
            t["outcome"], t["failing"], t["total"] = ("PASS" if failing == 0 else "FAIL"), failing, total
            t["outcome_source"] = f"{seq.name}: DONE line"
        else:
            t["outcome"], t["failing"], t["total"] = None, None, None
            t["outcome_source"] = "never finished"
        t.pop("done_final", None)
    if not any(t["outcome"] for t in tasks.values()):
        return None
    return {"tasks": tasks, "logs": logs, "seq": seq}


def find_patch(run_dir: Path, k: int) -> Path | None:
    for p in [run_dir / f"model_patch_{k}.diff", run_dir / "pro_eval" / str(k) / "replay" / "model.patch",
              run_dir / "pro_eval.moved" / str(k) / "replay" / "model.patch"]:
        if p.exists():
            return p
    return None


def source_label(run_dir: Path) -> str:
    """The run folder relative to the git repository that holds it (no absolute local paths)."""
    d = run_dir.resolve()
    for parent in [d, *d.parents]:
        if (parent / ".git").exists():
            return f"{parent.name}/{d.relative_to(parent)}"
    return d.name


def import_run(suite: str, run_dir: Path, out_root: Path) -> dict | None:
    parsed = parse_run(run_dir)
    if parsed is None:
        return None
    out = out_root / suite / run_dir.name
    out.mkdir(parents=True, exist_ok=True)
    tasks_meta = {}
    for k, t in sorted(parsed["tasks"].items()):
        src_trace = parsed["logs"] / str(k) / "run.jsonl"
        if src_trace.exists():
            with open(src_trace, "rb") as fi, gzip.open(out / f"trace_{k}.jsonl.gz", "wb", compresslevel=9) as fo:
                shutil.copyfileobj(fi, fo)
        patch = find_patch(run_dir, k)
        if patch is not None:
            shutil.copyfile(patch, out / f"patch_{k}.diff")
        tasks_meta[str(k)] = {**t, "has_trace": src_trace.exists(),
                              "patch_source": str(patch.relative_to(run_dir)) if patch else None}
    summary = parsed["logs"] / "harness_summary.json"
    if summary.exists():
        shutil.copyfile(summary, out / "harness_summary.json")
    meta = {"suite": suite, "run": run_dir.name, "source": source_label(run_dir),
            "dispatcher_log": str(parsed["seq"].relative_to(run_dir)),
            "imported_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "tasks": tasks_meta}
    (out / "run.json").write_text(json.dumps(meta, indent=1) + "\n")
    return meta


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--suite", required=True, help="a3 (development set) or a4 (held-out set)")
    ap.add_argument("--src", required=True, type=Path, help="folder that holds the run directories")
    ap.add_argument("--runs", nargs="*", help="run directory names (default: every importable run)")
    ap.add_argument("--out", type=Path, default=REPO / "data" / "runs")
    args = ap.parse_args()
    run_dirs = [args.src / r for r in args.runs] if args.runs else sorted(p for p in args.src.iterdir() if p.is_dir())
    n = 0
    for rd in run_dirs:
        meta = import_run(args.suite, rd, args.out)
        if meta is None:
            print(f"skip   {rd.name} (no trace logs or no graded task)", file=sys.stderr)
            continue
        outcomes = [t["outcome"] for t in meta["tasks"].values()]
        print(f"import {args.suite}/{rd.name}: {outcomes.count('PASS')} pass, {outcomes.count('FAIL')} fail, "
              f"{outcomes.count(None)} unfinished, of {len(outcomes)} tasks")
        n += 1
    print(f"{n} run(s) imported into {args.out / args.suite}")


if __name__ == "__main__":
    main()
