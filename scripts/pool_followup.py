"""Pool the main held-out score and the follow-up score: one table over every fresh labelled pair.

    python3 scripts/pool_followup.py      # reads results/score/a4/per_pair.csv, results/exploratory/budget_rule.csv,
                                          # results/followup/per_pair.csv; writes results/followup/pooled.md
v2 on the main held-out pairs is post hoc (chosen after those labels); on the follow-up pairs it is a prediction.
"""
from __future__ import annotations
import csv, sys
from pathlib import Path
REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from forkpoint.stats import Proportion

def main() -> None:
    main_rows = list(csv.DictReader(open(REPO / "results/score/a4/per_pair.csv")))
    expl = list(csv.DictReader(open(REPO / "results/exploratory/budget_rule.csv")))
    fu = list(csv.DictReader(open(REPO / "results/followup/per_pair.csv")))
    hits: dict[str, list[tuple[str, int]]] = {}
    def add(method, pair, hit): hits.setdefault(method, []).append((pair, int(hit)))
    for r in main_rows:
        if r["method"] == "forkpoint": add("Forkpoint v1 (frozen)", r["pair"], r["top3_hit"])
        if r["method"] == "forkpoint:textdiff": add("plain text diff", r["pair"], r["top3_hit"])
        if r["method"] == "opus:B2" and r["aggregation"] == "first": add("Opus 5.5 B2", r["pair"], r["top3_hit"])
    for r in expl:
        if r["suite"] == "a4" and r["variant"] == "rule-sum + no suppression": add("Forkpoint v2 (post hoc on main, predicted on follow-up)", r["pair"], r["hit"])
    for r in fu:
        name = {"v1 frozen": "Forkpoint v1 (frozen)", "v2 (sum + no suppression)": "Forkpoint v2 (post hoc on main, predicted on follow-up)",
                "plain text diff": "plain text diff", "Opus 5.5 B2": "Opus 5.5 B2"}.get(r["method"])
        if name: add(name, r["pair"], r["top3_hit"])
    # trivial baselines, added post hoc (docs/protocol.md 2026-12-06): "the last step" and "the last three steps"
    from forkpoint.runs import find_pair
    from forkpoint.trace import read_trace
    labels = {r["fail_trace"]: r for r in csv.DictReader(open(REPO / "data/labels_heldout.csv"))}
    pairs = sorted({pair for hs in hits.values() for pair, _ in hs})
    for pair in pairs:
        pr = find_pair(pair); lab = labels.get(pr.failing.key)
        if not lab: continue
        n = len(read_trace(pr.failing.trace_path).steps); lo, hi = int(lab["window_lo"]), int(lab["window_hi"])
        add("trivial: the last step (top-1)", pair, lo <= n <= hi)
        add("trivial: the last three steps (top-3)", pair, any(lo <= s <= hi for s in (n, n - 1, n - 2)))
    lines = ["# Pooled: main held-out (12) + follow-up pairs", "", "| method | n | top-3 (top-1 for the trivial top-1 row) | Wilson 95% |", "|---|---|---|---|"]
    for name, hs in hits.items():
        p = Proportion(sum(h for _, h in hs), len(hs)); lo, hi = p.wilson()
        lines.append(f"| {name} | {p.n} | {p.hits}/{p.n} ({p.hits/p.n:.0%}) | {lo:.0%}–{hi:.0%} |")
    out = REPO / "results/followup/pooled.md"; out.write_text("\n".join(lines) + "\n"); print("\n".join(lines))

if __name__ == "__main__":
    main()
