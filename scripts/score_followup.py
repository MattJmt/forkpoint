"""Score the follow-up pairs (docs/protocol.md, 2026-12-06 ~05:40): v1 (frozen), v2, v2a, the plain
text diff and Opus B2, on all follow-up pairs and on the content-failure stratum.

    python3 scripts/score_followup.py          # standard library; writes results/followup/
"""
from __future__ import annotations
import csv, json, sys
from dataclasses import replace
from pathlib import Path
REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from forkpoint.runs import find_pair
from forkpoint.rank import diagnose_pair, rank
from forkpoint.candidates import Candidate
from forkpoint.config import Config
from forkpoint.signature import load_trace, stop_reason_by_attempt, BUDGET_REASONS
from forkpoint.stats import Proportion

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
                    cands.append(Candidate(last, "budget", f"attempt {attempt} ends here on {reason}"))
        return [r.step for r in rank(cands, d.patches.differing, cfg)[:3]]
    return [r.step for r in d.ranked[:3]]

def opus_steps(pair_id: str) -> list[int] | None:
    p = REPO / "results" / "baseline" / pair_id / "opus_B2_1.headless.json"
    if not p.exists():
        return None
    rec = json.loads(p.read_text())
    cands = ((rec.get("answer") or {}).get("candidates")) or []
    return [c["step"] for c in cands if isinstance(c, dict) and isinstance(c.get("step"), int)][:3]

def main() -> None:
    draw = list(csv.DictReader(open(REPO / "data" / "followup_draw.csv")))
    labels = {}
    for r in csv.DictReader(open(REPO / "data" / "labels_heldout.csv")):
        labels[r["fail_trace"]] = r
    frozen = Config.load(REPO / "results" / "fit" / "config.json")
    variants = [("v1 frozen", frozen, False), ("v2 (sum + no suppression)", replace(frozen, rule="sum"), True),
                ("v2a (no suppression only)", frozen, True), ("plain text diff", replace(frozen, method="textdiff"), False)]
    rows = []
    for d in draw:
        if d.get("excluded"):
            continue
        pair = find_pair(d["pair"]); lab = labels.get(pair.failing.key)
        if not lab:
            print(f"no label yet: {d['pair']}"); continue
        lo, hi = int(lab["window_lo"]), int(lab["window_hi"])
        answers = {name: top3(pair, cfg, uns) for name, cfg, uns in variants}
        o = opus_steps(d["pair"])
        if o is not None: answers["Opus 5.5 B2"] = o
        for name, steps in answers.items():
            rows.append({"role": d["role"], "pair": d["pair"], "method": name, "label": lab["step"], "cause": lab["cause"],
                         "top3": ";".join(map(str, steps)), "top1_hit": int(bool(steps) and lo <= steps[0] <= hi),
                         "top3_hit": int(any(lo <= s <= hi for s in steps))})
    if not rows:
        sys.exit("no labelled follow-up pairs")
    out = REPO / "results" / "followup"; out.mkdir(exist_ok=True)
    with open(out / "per_pair.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    lines = ["# Follow-up pairs (docs/protocol.md, 2026-12-06)", ""]
    for scope, keep in (("all follow-up pairs", lambda r: True), ("content failures only (run ended on `done`)", lambda r: r["role"] == "followup-content"),
                        ("random pairs only (undrawn tasks)", lambda r: r["role"] == "followup-random")):
        lines += [f"## {scope}", "", "| method | n | top-1 | top-3 | top-3 Wilson 95% |", "|---|---|---|---|---|"]
        for name in dict.fromkeys(r["method"] for r in rows):
            rs = [r for r in rows if r["method"] == name and keep(r)]
            if not rs: continue
            p3 = Proportion(sum(r["top3_hit"] for r in rs), len(rs)); p1 = Proportion(sum(r["top1_hit"] for r in rs), len(rs))
            lo_, hi_ = p3.wilson()
            lines.append(f"| {name} | {len(rs)} | {p1.hits}/{p1.n} ({p1.hits/p1.n:.0%}) | {p3.hits}/{p3.n} ({p3.hits/p3.n:.0%}) | {lo_:.0%}–{hi_:.0%} |")
        lines.append("")
    (out / "summary.md").write_text("\n".join(lines) + "\n"); print("\n".join(lines))

if __name__ == "__main__":
    main()
