"""Post-hoc, exploratory: on the held-out pairs with a causal file, how often a method misses the
labelled step but still names the file the transplant check found.

    python3 scripts/exploratory_labels.py      (standard library only)

NOT part of the pre-registered evaluation. Written on 2026-12-08, after the held-out scores, to see
whether the step labels or the methods are the weak point. Reads results/score/a4/per_pair.csv
(primary aggregation: Forkpoint is deterministic, models use their first sample) and writes
results/exploratory/label_vs_file.md and .csv.
"""
from __future__ import annotations

import csv
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
METHODS = [("forkpoint", "Forkpoint (alignment)"), ("forkpoint:textdiff", "Forkpoint (line diff)"),
           ("opus:B1", "Opus 5.5, failing run only"), ("opus:B2", "Opus 5.5, both runs"), ("opus:B3", "Opus 5.5, windows"),
           ("fable:B2", "Fable 5.2, both runs"), ("fable:B3", "Fable 5.2, windows"),
           ("haiku:B2", "Haiku 5.5, both runs"), ("haiku:B3", "Haiku 5.5, windows")]


def main() -> None:
    rows = [r for r in csv.DictReader(open(REPO / "results/score/a4/per_pair.csv", newline=""))
            if r["role"] == "accuracy" and r["causal_files"] and r["aggregation"] in ("deterministic", "first")]
    out = []
    for method, name in METHODS:
        sel = [r for r in rows if r["method"] == method]
        if not sel:
            continue
        missed = [r for r in sel if r["top3_hit"] == "0"]
        named = [r for r in missed if r["file_hit_top3"] == "1"]
        out.append({"method": method, "name": name, "pairs_with_causal_file": len(sel),
                    "label_step_in_top3": len(sel) - len(missed), "causal_file_in_top3": sum(r["file_hit_top3"] == "1" for r in sel),
                    "missed_label": len(missed), "missed_label_but_named_file": len(named),
                    "pairs_missed_label_but_named_file": ";".join(r["pair"] for r in named)})
    dest = REPO / "results/exploratory"
    dest.mkdir(parents=True, exist_ok=True)
    with open(dest / "label_vs_file.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    lines = ["# Labelled step vs causal file (post hoc, exploratory)", "",
             "Held-out pairs where the transplant check found a causal file. Forkpoint is deterministic, models use their first sample.",
             "", "| method | pairs | label in top 3 | file in top 3 | missed label | missed label but named file |", "|---|---|---|---|---|---|"]
    lines += [f"| {r['name']} | {r['pairs_with_causal_file']} | {r['label_step_in_top3']} | {r['causal_file_in_top3']} | "
              f"{r['missed_label']} | {r['missed_label_but_named_file']} |" for r in out]
    (dest / "label_vs_file.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
