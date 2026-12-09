#!/usr/bin/env python3
"""Summarise the timing pilot: time to answer per condition (manual, opus, forkpoint).

    python3 scripts/score_pilot.py      # reads data/pilot_assignment.csv and data/sessions.csv,
                                        # writes results/pilot/{sessions.csv,summary.csv,summary.md}

Only sessions on the assigned pilot pairs, under their assigned condition, are counted. Times are
censored at the 10-minute cap. Time only: pilot failing runs have no blind label, so no accuracy is
computed (docs/protocol.md, 2026-12-06). The second table gives the by-hand times of the labelling
sessions (development, held-out, follow-up).
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path
from statistics import median

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from forkpoint.runs import find_pair  # noqa: E402
from forkpoint.score import CAP_S  # noqa: E402
from forkpoint.trace import read_trace  # noqa: E402

ORDER = ["manual", "opus", "forkpoint"]


def write(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    plan = list(csv.DictReader(open(REPO / "data/pilot_assignment.csv")))
    sessions = {}
    for s in csv.DictReader(open(REPO / "data/sessions.csv")):
        sessions.setdefault((s["pair"], s["condition"]), s)        # the first session of a pair counts
    rows = []
    for p in plan:
        s = sessions.get((p["pair"], p["condition"]))
        if not s:
            continue
        secs = float(s["seconds"])
        capped = secs >= CAP_S or "capped" in (s["note"] or "").lower()
        n = len(read_trace(find_pair(p["pair"]).failing.trace_path).steps)
        rows.append({"order": p["order"], "condition": p["condition"], "pair": p["pair"], "seconds": secs,
                     "capped": int(capped), "minutes_censored": round((CAP_S if capped else secs) / 60, 2),
                     "step": s["step"],
                     "steps_in_failing_run": n, "steps_before_end": n - int(s["step"]), "cause": s["cause"], "confidence": s["confidence"], "started_at": s["started_at"]})
    print(f"{len(rows)} of {len(plan)} pilot sessions recorded")
    if not rows:
        return
    out = REPO / "results/pilot"
    out.mkdir(parents=True, exist_ok=True)
    write(out / "sessions.csv", rows)
    summary = []
    for c in ORDER:
        m = [CAP_S if r["capped"] else r["seconds"] for r in rows if r["condition"] == c]
        if m:
            summary.append({"condition": c, "n": len(m), "capped": sum(r["capped"] for r in rows if r["condition"] == c),
                            "median_s": round(median(m), 1), "min_s": min(m), "max_s": max(m)})
    write(out / "summary.csv", summary)
    lines = ["# Timing pilot", "",
             f"{len(rows)} of {len(plan)} sessions, one participant, one session per pair, condition assigned at random "
             "(seed 2680). Seconds to an answer, censored at the 10-minute cap. Time only, no accuracy.", "",
             "| condition | n | capped | median (s) | range (s) |", "|---|---|---|---|---|"]
    lines += [f"| {s['condition']} | {s['n']} | {s['capped']} | {s['median_s']} | {s['min_s']}–{s['max_s']} |" for s in summary]
    late = sum(r["steps_before_end"] < 5 for r in rows)
    lines += ["", f"{late} of {len(rows)} answers are in the last five steps of the failing run.", "",
              "## By-hand labelling sessions", "", "| set | n | median (min) |", "|---|---|---|"]
    pilot = {p["pair"] for p in plan}
    main_set = {d["pair"] for d in csv.DictReader(open(REPO / "data/heldout_draw.csv")) if d["role"] == "accuracy"}
    group = lambda s: "development" if s["suite"] == "a3" else "held-out" if s["pair"] in main_set else "follow-up"
    hand = [s for (pair, cond), s in sessions.items() if cond == "manual" and pair not in pilot]
    for g in ("development", "held-out", "follow-up"):
        m = [min(float(s["seconds"]), CAP_S) / 60 for s in hand if group(s) == g]
        lines.append(f"| {g} | {len(m)} | {median(m):.1f} |")
    (out / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
