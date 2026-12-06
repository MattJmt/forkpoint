"""Seeded draw of the follow-up pairs (docs/protocol.md, change log 2026-12-06).

After the draw (2026-12-06): the pairs a4-t16 and a4-t24 turned out to have a failing run with no tool calls
(`e1_earlystop` has empty traces for tasks 16-24) and are marked `excluded` in data/followup_draw.csv; the
draw order and seed are unchanged so the pairs labelled before the finding stay valid.

    python3 scripts/draw_followup.py            # writes data/followup_draw.csv (refuses to overwrite)

Two strata, both among Assignment 4 runs with a non-empty final patch (the pairs `forkpoint pairs
--suite a4 --list` offers), excluding `l9_lb1long` and every failing run already labelled:
  random   one pair per held-out task the main draw did not use: failing run and passing partner
           drawn uniformly;
  content  every unlabelled failing run whose trace ends on `done` (the run submitted on its own,
           not at a cap), with a passing partner drawn uniformly.
Seed 26802. The labeller labels these blind before any v2 output exists.
"""
from __future__ import annotations
import csv, datetime as dt, gzip, json, random, subprocess, sys
from pathlib import Path
REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "data" / "followup_draw.csv"
SEED = 26802
EXCLUDE = {"l9_lb1long"}

def main() -> None:
    if OUT.exists():
        sys.exit(f"{OUT} exists; the draw is not repeated")
    pairs = [p for p in subprocess.run([sys.executable, "-m", "forkpoint", "pairs", "--suite", "a4", "--list"],
                                       capture_output=True, text=True, cwd=REPO).stdout.split() if p.startswith("a4-t")]
    by_task: dict[int, dict] = {}
    for p in pairs:
        task = int(p.split("-")[1][1:]); pas, fail = p.split("-", 2)[2].split("-vs-")
        if pas in EXCLUDE or fail in EXCLUDE:
            continue
        d = by_task.setdefault(task, {"fails": set(), "passes": set()}); d["fails"].add(fail); d["passes"].add(pas)
    main_draw = list(csv.DictReader(open(REPO / "data" / "heldout_draw.csv")))
    drawn_tasks = {int(str(r["task"]).lstrip("t")) for r in main_draw}
    labelled = {(int(str(r["task"]).lstrip("t")), r["fail_run"]) for r in csv.DictReader(open(REPO / "data" / "labels_heldout.csv"))}
    instance = {int(str(r["task"]).lstrip("t")): r["instance"] for r in main_draw}
    rng = random.Random(SEED)
    rows = []
    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    # stratum 1: one random pair per undrawn task
    for task in sorted(t for t in by_task if t not in drawn_tasks):
        fails = sorted(f for f in by_task[task]["fails"] if (task, f) not in labelled)
        passes = sorted(by_task[task]["passes"])
        if not fails or not passes:
            continue
        fail, pas = rng.choice(fails), rng.choice(passes)
        rows.append({"task": task, "role": "followup-random", "pair": f"a4-t{task}-{pas}-vs-{fail}", "fail_run": fail,
                     "pass_run": pas, "seed": SEED, "drawn_at": now})
    # stratum 2: every unlabelled failing run that ended on `done`
    for task in sorted(by_task):
        for fail in sorted(by_task[task]["fails"]):
            if (task, fail) in labelled:
                continue
            tp = REPO / "data" / "runs" / "a4" / fail / f"trace_{task}.jsonl.gz"
            if not tp.exists():
                continue
            reason = None
            with gzip.open(tp, "rt", encoding="utf-8") as fh:
                for line in fh:
                    if '"run_end"' in line:
                        try: reason = json.loads(line).get("reason")
                        except json.JSONDecodeError: pass
            if reason != "done":
                continue
            if any(r["fail_run"] == fail and r["task"] == task for r in rows):
                continue          # already drawn in stratum 1
            pas = rng.choice(sorted(by_task[task]["passes"]))
            rows.append({"task": task, "role": "followup-content", "pair": f"a4-t{task}-{pas}-vs-{fail}", "fail_run": fail,
                         "pass_run": pas, "seed": SEED, "drawn_at": now})
    with open(OUT, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["task", "role", "pair", "fail_run", "pass_run", "seed", "drawn_at"]); w.writeheader(); w.writerows(rows)
    print(f"wrote {OUT}: {sum(r['role']=='followup-random' for r in rows)} random, {sum(r['role']=='followup-content' for r in rows)} content-failure pairs")
    for r in rows: print(f"  {r['role']:17s} {r['pair']}")

if __name__ == "__main__":
    main()
