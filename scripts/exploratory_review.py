"""Post-hoc, exploratory: the checks asked for in the instructor's review of the blog post.

    python3 scripts/exploratory_review.py      (standard library only)

NOT part of the pre-registered evaluation. Written on 2026-12-09, after the held-out scores, from
results/score/a4/per_pair.csv and summary.csv (primary aggregation: Forkpoint is deterministic,
models use their first sample) and the transplant records. Writes results/exploratory/review_checks.md
and review_multifile.csv:

  1. the causal file on the pairs whose patches differ in more than one file, against the trivial
     answer that lists the differing files (top 3: guaranteed when a pair has at most 3 of them,
     otherwise 3 of n by chance; top 1: one differing file at random)
  2. top-1 step accuracy next to top-3
  3. the cost of the condensed input split into the shorter prompt (same model) and the cheaper model
  4. how much smaller the condensed prompt is (per-pair ratio of input tokens, both runs / windows)
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from statistics import median

REPO = Path(__file__).resolve().parent.parent
METHODS = [("forkpoint", "Forkpoint (alignment)"), ("forkpoint:textdiff", "Forkpoint (line diff)"),
           ("opus:B1", "Opus 5.5, failing run only"), ("opus:B2", "Opus 5.5, both runs"), ("opus:B3", "Opus 5.5, windows"),
           ("fable:B2", "Fable 5.2, both runs"), ("fable:B3", "Fable 5.2, windows"),
           ("haiku:B2", "Haiku 5.5, both runs"), ("haiku:B3", "Haiku 5.5, windows")]


def rows(path: str) -> list[dict]:
    return list(csv.DictReader(open(REPO / path, newline="")))


def main() -> None:
    per_pair = [r for r in rows("results/score/a4/per_pair.csv")
                if r["role"] == "accuracy" and r["aggregation"] in ("deterministic", "first")]
    summary = {r["method"]: r for r in rows("results/score/a4/summary.csv") if r.get("headline") == "1"}
    out = ["# Checks from the review of the blog post (post hoc, exploratory)", "",
           "Held-out accuracy pairs. Forkpoint is deterministic, models use their first sample.", ""]

    # 1. causal file on the multi-file pairs
    causal_pairs = sorted({r["pair"] for r in per_pair if r["causal_files"]})
    n_files = {}
    for p in causal_pairs:
        rec = json.loads((REPO / "results/transplant" / p / "results.json").read_text())
        n_files[p] = len(rec["files"])
    multi = [p for p in causal_pairs if n_files[p] > 1]
    trivial3 = sum(1.0 if n_files[p] <= 3 else 3 / n_files[p] for p in multi)
    trivial1 = sum(1 / n_files[p] for p in multi)
    out += ["## 1. Causal file, pairs whose patches differ in more than one file", "",
            f"{len(causal_pairs)} pairs have a causal file. Differing files per pair: "
            + ", ".join(f"{p.split('-vs-')[0]} {n_files[p]}" for p in causal_pairs) + ".", "",
            "| method | multi-file pairs | file in top 3 | file in top 1 |", "|---|---|---|---|"]
    table = []
    for method, name in METHODS:
        sel = [r for r in per_pair if r["method"] == method and r["pair"] in multi]
        if not sel:
            continue
        t3, t1 = sum(r["file_hit_top3"] == "1" for r in sel), sum(r["file_hit_top1"] == "1" for r in sel)
        table.append({"method": method, "name": name, "pairs": len(sel), "file_top3": t3, "file_top1": t1})
        out.append(f"| {name} | {len(sel)} | {t3} | {t1} |")
    out += [f"| trivial: list the differing files | {len(multi)} | {trivial3:.2f} expected "
            f"(at least {sum(n_files[p] <= 3 for p in multi)}) | {trivial1:.2f} expected |", ""]
    with open(REPO / "results/exploratory/review_multifile.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(table[0]))
        w.writeheader()
        w.writerows(table)

    # 2. top-1 next to top-3
    out += ["## 2. Labelled step: top 1 and top 3", "", "| method | top 1 | top 3 |", "|---|---|---|"]
    for method, name in METHODS:
        s = summary.get(method)
        if s:
            out.append(f"| {name} | {s['top1_hits']}/{s['top1_n']} | {s['top3_hits']}/{s['top3_n']} |")
    out.append("")

    # 3. cost split
    cost = {m: float(summary[m]["median_cost_usd"]) for m in ("opus:B2", "opus:B3", "haiku:B3")}
    out += ["## 3. Cost of the windows, split", "",
            f"Median cost per pair: Opus both runs ${cost['opus:B2']:.4f}, Opus windows ${cost['opus:B3']:.4f}, "
            f"Haiku windows ${cost['haiku:B3']:.4f}.",
            f"Shorter prompt, same model (Opus both runs / Opus windows): {cost['opus:B2'] / cost['opus:B3']:.1f}x.",
            f"Cheaper model, same input (Opus windows / Haiku windows): {cost['opus:B3'] / cost['haiku:B3']:.1f}x.", ""]

    # 4. prompt size
    out += ["## 4. Prompt size, both runs / windows", "", "| model | median per-pair ratio of input tokens | range |", "|---|---|---|"]
    for fam in ("opus", "fable", "haiku"):
        b2 = {r["pair"]: float(r["input_tokens"]) for r in per_pair if r["method"] == f"{fam}:B2" and r["input_tokens"]}
        b3 = {r["pair"]: float(r["input_tokens"]) for r in per_pair if r["method"] == f"{fam}:B3" and r["input_tokens"]}
        ratio = [b2[p] / b3[p] for p in b2 if b3.get(p)]
        out.append(f"| {fam} | {median(ratio):.1f} | {min(ratio):.1f} to {max(ratio):.1f} |")
    (REPO / "results/exploratory/review_checks.md").write_text("\n".join(out) + "\n")
    print("\n".join(out))


if __name__ == "__main__":
    main()
