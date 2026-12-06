"""`pilot`: run the next timing-pilot session with its assigned condition and aids.

The pilot pairs and their conditions come from data/pilot_assignment.csv (seeded, balanced). The
pilot starts only after every held-out accuracy pair's failing run has a blind label, because a
pilot pair shares its task with an accuracy pair. For the `opus` condition the aid is Opus 5.5's
B2 answer for the pair; for `forkpoint` it is `forkpoint diff` (top 3 with reasons) and the HTML
view; `manual` has no aid. Aids are written next to the session folder, in
work/<pair>__<condition>_aid/, which the session does not wipe.
"""
from __future__ import annotations

import csv
import json
import os
from pathlib import Path

from .config import Config
from .runs import REPO, find_pair
from .session import WORK, labels, run_session, sessions

ASSIGNMENT = REPO / "data" / "pilot_assignment.csv"
DRAW = REPO / "data" / "heldout_draw.csv"
FROZEN_CONFIG = REPO / "results" / "fit" / "config.json"


def _baseline_dir() -> Path:
    return Path(os.environ.get("FORKPOINT_BASELINE_DIR") or REPO / "results" / "baseline")


def _accuracy_labels_missing() -> list[str]:
    acc = [r for r in csv.DictReader(open(DRAW)) if r["role"] == "accuracy"]
    have = labels("a4")
    return [f"a4-t{r['task']}-{r['fail_run']}" for r in acc if f"a4-t{r['task']}-{r['fail_run']}" not in have]


def opus_aid(pair, out: Path) -> Path:
    cands = [_baseline_dir() / pair.id / f"opus_B2_1{suf}.json" for suf in (".headless", "")]
    src = next((c for c in cands if c.exists()), None)
    if src is None:
        raise SystemExit(f"no Opus B2 answer for {pair.id} under {_baseline_dir()}; run scripts/baseline.py "
                         f"{pair.id} --models opus --conditions B2 --samples 1 first")
    rec = json.loads(src.read_text())
    ans = (rec.get("answer") or {}).get("candidates") or []
    lines = [f"Claude Opus 5.5, given both traces (condition B2), on pair {pair.id}", ""]
    if not ans:
        lines.append(f"(no usable answer: {rec.get('error') or rec.get('parse_problem')})")
    for i, c in enumerate(ans, 1):
        lines.append(f"{i}. step {c.get('step')}  [{c.get('cause')}]")
        lines.append(f"   {c.get('reason', '')}")
    path = out / "opus_answer.txt"
    path.write_text("\n".join(lines) + "\n")
    return path


def forkpoint_aid(pair, out: Path) -> Path:
    from .html import render_html
    from .rank import diagnose_pair
    from .signature import load_trace
    cfg = Config.load(FROZEN_CONFIG) if FROZEN_CONFIG.exists() else Config()
    d = diagnose_pair(pair, cfg)
    lines = [f"forkpoint diff {pair.id}  (frozen configuration)", ""]
    for i, r in enumerate(d.top(3), 1):
        lines.append(f"{i}. step {r.step}  score {r.score:g}  [{r.kind}]")
        lines.append(f"   {r.reason}")
    (out / "forkpoint.txt").write_text("\n".join(lines) + "\n")
    patch = lambda tr: tr.patch_path.read_text(errors="replace") if tr.patch_path else ""
    html = render_html(pair, d, load_trace(pair.passing.trace_path), load_trace(pair.failing.trace_path),
                       patch(pair.passing), patch(pair.failing))
    (out / "forkpoint.html").write_text(html)
    return out / "forkpoint.txt"


def run(args) -> None:
    rows = list(csv.DictReader(open(ASSIGNMENT)))
    done = {s["pair"] for s in sessions()}
    todo = [r for r in rows if r["pair"] not in done]
    if getattr(args, "status", False) or not todo:
        for r in rows:
            print(f"{int(r['order']):2d}. {r['condition']:<9} {r['pair']:<48} {'done' if r['pair'] in done else '-'}")
        if not todo:
            print("every pilot session is done")
        return
    missing = _accuracy_labels_missing()
    if missing and os.environ.get("FORKPOINT_UNBLIND") != "1":
        raise SystemExit(f"not yet: {len(missing)} held-out accuracy failing run(s) have no blind label "
                         f"({', '.join(missing[:3])}{'...' if len(missing) > 3 else ''}).\n"
                         "The pilot shares tasks with the accuracy pairs, so finish those labels first.")
    r = todo[0]
    pair, cond = find_pair(r["pair"]), r["condition"]
    aid = WORK / f"{pair.id}__{cond}_aid"
    aid.mkdir(parents=True, exist_ok=True)
    print(f"Pilot session {r['order']} of {len(rows)}: condition {cond}")
    if cond == "opus":
        print(f"Aid: {opus_aid(pair, aid)}  (open it once the timer runs)")
    elif cond == "forkpoint":
        print(f"Aid: {forkpoint_aid(pair, aid)} and {aid / 'forkpoint.html'}  (open them once the timer runs)")
    else:
        print("No aid: by hand only.")
    run_session(pair, cond)
