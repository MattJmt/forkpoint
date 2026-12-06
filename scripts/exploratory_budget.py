"""Post-hoc, exploratory: what the held-out score would be under two changes to the budget signal.

    .venv/bin/python scripts/exploratory_budget.py      (standard library only; .venv not needed)

NOT the pre-registered result. Written on 2026-12-06 after the held-out labels and scores were seen
(docs/protocol.md change log). Both suites are scored with the frozen configuration and with:
  (b) budget weight raised to 5.0 (above the file-state weight 4.5), everything else frozen;
  (c) as (b), and the budget candidate is added whenever the failing run ends on a budget reason,
      even if the passing run's attempt also did (the frozen rule suppresses it then).
The ranking modules are not modified: variant (c) appends the candidate and re-ranks with the frozen
`rank`. Writes results/exploratory/budget_rule.md and .csv.
"""
from __future__ import annotations
import copy, csv, json, sys
from pathlib import Path
REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from forkpoint.runs import all_pairs, find_pair
from forkpoint.rank import diagnose_pair, rank
from forkpoint.candidates import Candidate
from forkpoint.config import Config
from forkpoint.signature import load_trace, stop_reason_by_attempt, BUDGET_REASONS
from forkpoint.stats import Proportion

def labels_of(path: Path) -> dict:
    out = {}
    for r in csv.DictReader(open(path)):
        out[r["fail_trace"]] = r            # last row wins (relabels append)
    return out

def cases(suite: str):
    if suite == "a3":
        labs = labels_of(REPO / "data/labels.csv")
        return [(p, labs.get(p.failing.key)) for p in all_pairs("a3")]
    labs = labels_of(REPO / "data/labels_heldout.csv")
    draw = [r for r in csv.DictReader(open(REPO / "data/heldout_draw.csv")) if r["role"] == "accuracy"]
    return [(find_pair(r["pair"]), labs.get(f"{r['task']}-{r['fail_run']}") or labs.get(find_pair(r["pair"]).failing.key)) for r in draw]

def variants():
    from dataclasses import replace
    frozen = Config.load(REPO / "results/fit/config.json")
    raised = copy.deepcopy(frozen); raised.weights["budget"] = 5.0
    ssum = replace(frozen, rule="sum")
    return [("frozen", frozen, False),
            ("no suppression (rule change only)", frozen, True),
            ("budget 5.0", raised, False),
            ("budget 5.0 + no suppression", raised, True),
            ("rule-sum (pre-registered ablation)", ssum, False),
            ("rule-sum + no suppression", ssum, True)]

def top3(pair, cfg: Config, unsuppress: bool) -> list[int]:
    d = diagnose_pair(pair, cfg)
    cands = list(d.candidates)
    if unsuppress:
        f = load_trace(pair.failing.trace_path)
        have = {c.step for c in cands if c.kind == "budget"}
        for attempt, reason in stop_reason_by_attempt(f).items():
            if reason in BUDGET_REASONS:
                last = max(s.n for s in f.steps if s.attempt == attempt)
                if last not in have:
                    cands.append(Candidate(last, "budget", f"attempt {attempt} ends here on {reason} (exploratory: not suppressed)"))
        ranked = rank(cands, d.patches.differing, cfg)
    else:
        ranked = d.ranked
    return [r.step for r in ranked[:3]]

rows, summary = [], []
for suite in ("a3", "a4"):
    cs = [(p, l) for p, l in cases(suite) if l]
    for name, cfg, uns in variants():
        hits = 0
        for pair, lab in cs:
            steps = top3(pair, cfg, uns)
            lo, hi = int(lab["window_lo"]), int(lab["window_hi"])
            hit = any(lo <= s <= hi for s in steps)
            hits += hit
            rows.append({"suite": suite, "variant": name, "pair": pair.id, "label": lab["step"], "cause": lab["cause"],
                         "top3": ";".join(map(str, steps)), "hit": int(hit)})
        lo_, hi_ = Proportion(hits, len(cs)).wilson()
        summary.append({"suite": suite, "variant": name, "n": len(cs), "top3_hits": hits, "top3_rate": round(hits / len(cs), 3),
                        "ci_lo": round(lo_, 3), "ci_hi": round(hi_, 3)})
out = REPO / "results/exploratory"; out.mkdir(exist_ok=True)
with open(out / "budget_rule.csv", "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
lines = ["# Exploratory (post-hoc): the budget signal on the held-out set", "",
         "Written after the held-out labels and scores were seen; NOT the pre-registered result (see docs/protocol.md).",
         "Frozen configuration throughout except the budget weight; variant (c) also disables the rule that suppresses the",
         "budget candidate when the passing run's attempt ran out of budget too.", "",
         "| suite | variant | n | top-3 hits | top-3 rate | Wilson 95% |", "|---|---|---|---|---|---|"]
for s in summary:
    lines.append(f"| {s['suite']} | {s['variant']} | {s['n']} | {s['top3_hits']} | {s['top3_rate']:.0%} | {s['ci_lo']:.0%}–{s['ci_hi']:.0%} |")
names = [v[0] for v in variants()]
lines += ["", "Per pair (a4): label, cause, top 3 under each variant", "",
          "| pair | label | cause | " + " | ".join(names) + " |", "|---|---|---|" + "---|" * len(names)]
by = {}
for r in rows:
    if r["suite"] == "a4": by.setdefault(r["pair"], {})[r["variant"]] = r
mark = lambda r: f"{r['top3']} {'HIT' if r['hit'] else ''}".strip()
for pair, d in by.items():
    lines.append(f"| {pair} | {d['frozen']['label']} | {d['frozen']['cause']} | " + " | ".join(mark(d[n]) for n in names) + " |")
(out / "budget_rule.md").write_text("\n".join(lines) + "\n")
print("\n".join(lines))
