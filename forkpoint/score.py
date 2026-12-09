"""Score Forkpoint, its ablations and the model baselines against the blind labels and the transplant
results, and summarize the timed sessions.

    python3 -m forkpoint score [--suite a4|a3] [--config results/fit/config.json] [--out results/score]
                               [--role accuracy|pilot|all] [--primary first|majority|any] [--all-partners]

Inputs (each may be missing; a missing input leaves blanks and is named in summary.md):
    data/heldout_draw.csv                      the held-out pairs (suite a4)
    data/labels.csv, data/labels_heldout.csv   blind label windows, one per failing run
    results/baseline/<pair>/<model>_<cond>_<n>.json   one model call each (scripts/baseline.py)
    results/transplant/<pair>/results.json     which differing files are causal
    data/sessions.csv                          timed diagnoses

Outputs: per_pair.csv (one row per method and pair, and per model sample), summary.csv (rates with
Wilson 95% intervals), timing.csv and sessions_scored.csv, summary.md.

Hits. A step hits the label when it lies inside the window (label step +-2). A step's files are the
repository paths its tool call names (its signature targets); the same rule applies to Forkpoint's
steps and to the steps a model names, so the file-level comparison is fair. A candidate hits the
transplant when one of its files is causal. A model sample that produced no usable answer (refusal,
error, unparseable JSON) counts as a miss.

Blinding: the guard of `diff` applies. Held-out (a4) pairs are not scored before the `frozen` tag,
development (a3) pairs not before the seven manual sessions; FORKPOINT_UNBLIND=1 overrides.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import re
import sys
import time
from dataclasses import replace
from pathlib import Path

from .config import SIGNALS, Config
from .fit import (Case, Prepared, case_from_pair, evaluate_full, hit, label_rank, prepare, read_labels,
                  strict)
from .heldout import DRAW_FILE, read_draw
from .runs import DEV_SUITE, HELDOUT_SUITE, REPO, Pair, all_pairs
from .session import HELDOUT_LABELS, LABELS, SESSIONS, repo_rev
from .stats import Proportion, censored_median, median, proportion

SCORE_DIR = REPO / "results" / "score"
BASELINE_DIR = REPO / "results" / "baseline"
TRANSPLANT_DIR = REPO / "results" / "transplant"
FIT_CONFIG = REPO / "results" / "fit" / "config.json"
CAP_S = 600.0                      # the 10-minute cap on manual sessions (protocol, 2026-12-05)
TOP = 3

# <model>_<condition>_<sample>.json, with an optional transport infix written by scripts/baseline.py
# since the headless runs (opus_B2_1.headless.json); the infix does not change the scoring.
_MODEL_FILE = re.compile(r"^(opus|fable|haiku)_(B[123])_(\d+)(?:\.(?:direct|batch|headless))?\.json$")

PER_PAIR_FIELDS = ["suite", "role", "pair", "task", "fail_run", "pass_run", "method", "family", "model",
                   "condition", "sample", "aggregation", "steps", "files", "cand_files", "label_step", "label_lo",
                   "label_hi", "label_cause", "top1_hit", "top3_hit", "label_rank", "transplant_status",
                   "causal_files", "file_hit_top1", "file_hit_top3", "cand_file_hit_top3", "input_tokens",
                   "output_tokens", "cost_usd", "wall_s", "parsed_ok", "error"]


# --------------------------------------------------------------------------- inputs

def load_config(path: Path | None) -> tuple[Config, str]:
    if path and path.exists():
        return Config.load(path), f"fitted configuration from {path}"
    return Config(), "PRIORS: no fitted configuration found (results/fit/config.json); weights are unfitted"


def model_results(pair_id: str, root: Path = BASELINE_DIR) -> list[dict]:
    """Every recorded model call for a pair, sorted by model, condition, sample."""
    out = []
    d = root / pair_id
    if not d.is_dir():
        return out
    for p in sorted(d.iterdir()):
        m = _MODEL_FILE.match(p.name)
        if not m:
            continue
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            rec = {"error": f"unreadable: {e}", "answer": None}
        rec.update(model=m.group(1), condition=m.group(2), sample=int(m.group(3)), file=str(p))
        out.append(rec)
    return sorted(out, key=lambda r: (r["model"], r["condition"], r["sample"]))


def transplant_result(pair_id: str, root: Path = TRANSPLANT_DIR) -> tuple[str, list[str]]:
    """(status, causal files). Status: missing | not graded | controls disagree | no causal file | ok."""
    p = root / pair_id / "results.json"
    if not p.exists():
        return "missing", []
    try:
        res = json.loads(p.read_text())
    except (OSError, json.JSONDecodeError):
        return "unreadable", []
    files = res.get("files") or []
    graded = [f for f in files if (f.get("grade") or {}).get("status") == "graded"]
    causal = sorted(f["file"] for f in files if (f.get("grade") or {}).get("resolved") == 1)
    if not graded:
        return "not graded", []
    if res.get("controls_agree") is False:
        return "controls disagree", causal
    return ("ok" if causal else "no causal file"), causal


def steps_of(rec: dict) -> list[int]:
    cands = ((rec.get("answer") or {}).get("candidates")) or []
    return [c["step"] for c in cands if isinstance(c, dict) and isinstance(c.get("step"), int)]


# --------------------------------------------------------------------------- scoring one pair

def _files_hit(files_per_step: list[tuple[str, ...]], causal: list[str], top: int) -> bool | None:
    if not causal:
        return None
    return any(set(fs) & set(causal) for fs in files_per_step[:top])


def _row(case: Case, method: str, family: str, steps: list[int], files: list[tuple[str, ...]],
         cand_files: list[tuple[str, ...]], tstatus: str, causal: list[str], **extra) -> dict:
    class _R:                                  # the small shape `hit` and `label_rank` expect
        def __init__(self, step): self.step = step
    ranked = [_R(s) for s in steps]
    row = {"suite": case.suite, "role": case.role, "pair": case.pair_id, "task": case.task, "fail_run": case.fail_run,
           "pass_run": case.pass_run, "method": method, "family": family, "model": "", "condition": "", "sample": "",
           "aggregation": "deterministic", "steps": ";".join(map(str, steps)),
           "files": ";".join("|".join(f) for f in files), "cand_files": ";".join("|".join(f) for f in cand_files),
           "label_step": case.label_step if case.label_step is not None else "",
           "label_lo": case.window[0] if case.window else "", "label_hi": case.window[1] if case.window else "",
           "label_cause": case.label_cause or "",
           "top1_hit": _b(hit(ranked, case.window, 1)), "top3_hit": _b(hit(ranked, case.window, TOP)),
           "label_rank": label_rank(ranked, case.window) or "", "transplant_status": tstatus,
           "causal_files": ";".join(causal), "file_hit_top1": _b(_files_hit(files, causal, 1)),
           "file_hit_top3": _b(_files_hit(files, causal, TOP)),
           "cand_file_hit_top3": _b(_files_hit(cand_files, causal, TOP)) if cand_files else "",
           "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "wall_s": "", "parsed_ok": True, "error": ""}
    row.update(extra)
    return row


def _b(v) -> str | int:
    return "" if v is None else int(bool(v))


def forkpoint_variants(cfg: Config) -> list[tuple[str, Config]]:
    out = [("forkpoint", cfg), ("forkpoint:priors", Config()), ("forkpoint:strict", strict(cfg)),
           ("forkpoint:textdiff", replace(cfg, method="textdiff"))]
    out += [(f"forkpoint:without-{g}", cfg.without(g)) for g in SIGNALS]
    out += [(f"forkpoint:rule-{r}", replace(cfg, rule=r)) for r in ("sum", "earliest")]
    return out


def score_forkpoint(pre: Prepared, cfg: Config, tstatus: str, causal: list[str]) -> list[dict]:
    rows = []
    targets = pre.targets
    for name, variant in forkpoint_variants(cfg):
        t0 = time.perf_counter()
        cands, ranked = evaluate_full(pre, variant)
        wall = round(time.perf_counter() - t0, 4)
        steps = [r.step for r in ranked[:TOP]]
        files = [targets.get(s, ()) for s in steps]
        by_step: dict[int, set] = {}
        for c in cands:
            by_step.setdefault(c.step, set()).update(c.files)
        cand_files = [tuple(sorted(by_step.get(s, set()) | set(targets.get(s, ())))) for s in steps]
        rows.append(_row(pre.case, name, "forkpoint", steps, files, cand_files, tstatus, causal, wall_s=wall))
    return rows


def _agg(samples: list[dict], how: str) -> dict:
    """Combine the per-sample rows of one model/condition on one pair into one row."""
    base = dict(samples[0])
    n = len(samples)
    def comb(key):
        vals = [s[key] for s in samples if s[key] != ""]
        if not vals:
            return ""
        if how == "first":
            return samples[0][key]
        hits = sum(int(v) for v in vals)
        return int(hits > n / 2) if how == "majority" else int(hits > 0)
    for key in ("top1_hit", "top3_hit", "file_hit_top1", "file_hit_top3"):
        base[key] = comb(key)
    ranks = [s["label_rank"] for s in samples if s["label_rank"] != ""]
    base["label_rank"] = (samples[0]["label_rank"] if how == "first" else (min(ranks) if ranks else ""))
    base["sample"] = samples[0]["sample"] if how == "first" else f"1-{n}"
    base["aggregation"] = how
    if how != "first":
        for key in ("input_tokens", "output_tokens", "cost_usd"):
            base[key] = round(sum(float(s[key] or 0) for s in samples), 6)
        base["wall_s"] = round(sum(float(s["wall_s"] or 0) for s in samples), 1)
        base["steps"] = " / ".join(s["steps"] for s in samples)
        base["parsed_ok"] = all(s["parsed_ok"] for s in samples)
        base["error"] = "; ".join(e for e in (s["error"] for s in samples) if e)
    return base


def billed_input(rec: dict) -> int:
    """Prompt tokens billed for a call: uncached input plus cache writes and cache reads (the headless
    CLI records most of the prompt under the cache fields)."""
    return sum(int(rec.get(k) or 0) for k in ("input_tokens", "cache_creation_tokens", "cache_read_tokens"))


def score_models(pre: Prepared, recs: list[dict], tstatus: str, causal: list[str], primary: str) -> list[dict]:
    rows = []
    targets = pre.targets
    groups: dict[tuple[str, str], list[dict]] = {}
    for rec in recs:
        steps = steps_of(rec)[:TOP]
        ok = bool(rec.get("parsed_ok")) and bool(steps)
        files = [targets.get(s, ()) for s in steps]
        row = _row(pre.case, f"{rec['model']}:{rec['condition']}", rec["model"], steps if ok else [], files if ok else [],
                   [], tstatus, causal, model=rec["model"], condition=rec["condition"], sample=rec["sample"],
                   aggregation="sample", input_tokens=billed_input(rec), output_tokens=rec.get("output_tokens") or 0,
                   cost_usd=rec.get("cost_usd") or 0.0, wall_s=rec.get("wall_s") or "", parsed_ok=ok,
                   error=rec.get("error") or rec.get("parse_problem") or "")
        if not ok and pre.case.window is not None:
            row["top1_hit"] = row["top3_hit"] = 0          # no usable answer: a miss, not a blank
        if not ok and causal:
            row["file_hit_top1"] = row["file_hit_top3"] = 0
        rows.append(row)
        groups.setdefault((rec["model"], rec["condition"]), []).append(row)
    for samples in groups.values():
        samples.sort(key=lambda r: r["sample"])
        for how in ("first", "majority", "any"):
            rows.append(_agg(samples, how))
    return rows


# --------------------------------------------------------------------------- the pairs to score

def heldout_cases(labels: dict, roles: set[str], all_partners: bool) -> tuple[list[Case], list[str]]:
    notes = []
    draw = read_draw()
    if not draw:
        return [], [f"no held-out draw at {DRAW_FILE}: run `python3 -m forkpoint draw --seed 2680`"]
    by_id = {p.id: p for p in all_pairs(HELDOUT_SUITE)}
    cases = []
    for r in draw:
        if r["role"] not in roles:
            continue
        pair = by_id.get(r["pair"])
        if pair is None:
            notes.append(f"drawn pair {r['pair']} is not among the imported runs")
            continue
        cases.append(case_from_pair(pair, labels.get(pair.failing.key), r["role"]))
        if all_partners and r["role"] == "accuracy":
            for other in by_id.values():
                if other.failing.key == pair.failing.key and other.id != pair.id:
                    cases.append(case_from_pair(other, labels.get(pair.failing.key), "partner"))
    return cases, notes


def dev_cases_all(labels: dict) -> list[Case]:
    return [case_from_pair(p, labels.get(p.failing.key)) for p in all_pairs(DEV_SUITE)]


# --------------------------------------------------------------------------- timing

def timing_rows(suite: str, labels: dict, sessions: list[dict], pairs_by_id: dict[str, Pair]) -> list[dict]:
    rows = []
    for s in sessions:
        if s.get("suite") != suite:
            continue
        secs = float(s["seconds"])
        capped = "capped" in (s.get("note") or "").lower() or secs >= CAP_S
        pair = pairs_by_id.get(s["pair"])
        lab = labels.get(pair.failing.key) if pair else None
        correct = ""
        if lab:
            correct = int(int(lab["window_lo"]) <= int(s["step"]) <= int(lab["window_hi"]))
        rows.append({"suite": suite, "pair": s["pair"], "fail_run": s["fail_run"], "condition": s["condition"],
                     "seconds": secs, "minutes": round(secs / 60, 2), "capped": int(capped),
                     "censored_seconds": min(secs, CAP_S) if not capped else CAP_S, "step": s["step"],
                     "cause": s["cause"], "confidence": s["confidence"], "correct": correct,
                     "label_cause_match": int(lab["cause"] == s["cause"]) if lab else "", "started_at": s["started_at"],
                     "repo_rev": s.get("repo_rev", "")})
    return rows


def timing_summary(rows: list[dict]) -> list[dict]:
    out = []
    for cond in sorted({r["condition"] for r in rows}):
        rs = [r for r in rows if r["condition"] == cond]
        med, cens = censored_median([r["seconds"] for r in rs], [bool(r["capped"]) for r in rs], CAP_S)
        correct = proportion([r["correct"] for r in rs])
        out.append({"condition": cond, "n": len(rs), "n_capped": sum(r["capped"] for r in rs),
                    "median_s": round(med, 1) if med is not None else "", "median_censored": int(cens),
                    "median_minutes": round(med / 60, 2) if med is not None else "",
                    "min_s": min(r["seconds"] for r in rs), "max_s": max(r["seconds"] for r in rs),
                    **correct.row("correct")})
    return out


# --------------------------------------------------------------------------- aggregation

def summarize(rows: list[dict], primary: str) -> list[dict]:
    """One row per (role, method, aggregation): proportions with Wilson intervals and medians."""
    keys = sorted({(r["role"], r["method"], r["family"], r["model"], r["condition"], r["aggregation"]) for r in rows})
    out = []
    for role, method, family, model, cond, agg in keys:
        rs = [r for r in rows if (r["role"], r["method"], r["aggregation"]) == (role, method, agg)]
        p1, p3 = proportion(r["top1_hit"] for r in rs), proportion(r["top3_hit"] for r in rs)
        f1, f3 = proportion(r["file_hit_top1"] for r in rs), proportion(r["file_hit_top3"] for r in rs)
        c3 = proportion(r["cand_file_hit_top3"] for r in rs)
        costs = [float(r["cost_usd"]) for r in rs if r["cost_usd"] != ""]
        toks = [float(r["input_tokens"]) for r in rs if r["input_tokens"] != ""]
        walls = [float(r["wall_s"]) for r in rs if r["wall_s"] != ""]
        headline = (role == "accuracy") and (agg == "deterministic" or agg == primary)
        out.append({"role": role, "method": method, "family": family, "model": model, "condition": cond,
                    "aggregation": agg, "headline": int(headline), "n_pairs": len({r["pair"] for r in rs}),
                    "n_rows": len(rs), **p1.row("top1"), **p3.row("top3"), **f1.row("file_top1"), **f3.row("file_top3"),
                    **c3.row("cand_file_top3"), "median_cost_usd": round(median(costs), 4) if costs else "",
                    "median_input_tokens": round(median(toks)) if toks else "",
                    "median_wall_s": round(median(walls), 2) if walls else "",
                    "n_unparsed": sum(1 for r in rs if not r["parsed_ok"])})
    return out


# --------------------------------------------------------------------------- report

def write_outputs(out: Path, rows: list[dict], summary: list[dict], timing: list[dict], tsum: list[dict],
                  notes: list[str], meta: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    _write_csv(out / "per_pair.csv", rows, PER_PAIR_FIELDS)
    _write_csv(out / "summary.csv", summary)
    _write_csv(out / "sessions_scored.csv", timing)
    _write_csv(out / "timing.csv", tsum)
    (out / "meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    lines = [f"# Scores: suite {meta['suite']}", "",
             f"Run {meta['run_at']} on commit {meta['repo_rev']}; {meta['config_note']}; primary aggregation over model "
             f"samples: `{meta['primary']}` (secondary: majority of 3, any of 3). {meta['n_cases']} pair(s) scored: "
             f"{meta['roles']}.", ""]
    if notes:
        lines += ["## Missing or partial inputs", ""] + [f"- {n}" for n in notes] + [""]
    lines += ["## Headline (accuracy pairs; Wilson 95% intervals)", "",
              "| method | n | top-1 | top-3 | top-3 95% CI | file top-1 | file top-3 | median cost (USD) | median input tokens | unparsed |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for s in summary:
        if not s["headline"]:
            continue
        lines.append(f"| {s['method']} | {s['top3_n'] or s['n_pairs']} | {_pct(s['top1_rate'])} | {_pct(s['top3_rate'])} "
                     f"| {_pct(s['top3_lo'])}-{_pct(s['top3_hi'])} | {_pct(s['file_top1_rate'])} ({s['file_top1_n']}) "
                     f"| {_pct(s['file_top3_rate'])} ({s['file_top3_n']}) | {s['median_cost_usd']} | {s['median_input_tokens']} "
                     f"| {s['n_unparsed']} |")
    lines += ["", "Blank cells: no label (step accuracy) or no causal file from the transplant check (file accuracy) "
              "for those pairs. `n` in parentheses is the number of pairs the file-level rate is computed on.", ""]
    others = [s for s in summary if not s["headline"]]
    if others:
        lines += ["## Secondary rows", "", "| role | method | aggregation | n | top-1 | top-3 | file top-3 |", "|---|---|---|---|---|---|---|"]
        lines += [f"| {s['role']} | {s['method']} | {s['aggregation']} | {s['top3_n'] or s['n_pairs']} | {_pct(s['top1_rate'])} "
                  f"| {_pct(s['top3_rate'])} | {_pct(s['file_top3_rate'])} |" for s in others]
        lines.append("")
    lines += ["## Timed sessions", ""]
    if tsum:
        lines += ["| condition | n | capped | median time | correct |", "|---|---|---|---|---|"]
        for t in tsum:
            med = ("" if t["median_s"] == "" else (f">= {CAP_S / 60:.0f} min (censored)" if t["median_censored"] else f"{t['median_minutes']} min"))
            lines.append(f"| {t['condition']} | {t['n']} | {t['n_capped']} | {med} | {_pct(t['correct_rate'])} ({t['correct_n']}) |")
        lines.append("")
        lines.append(f"Times are censored at the {CAP_S / 60:.0f}-minute cap; a capped session counts as {CAP_S / 60:.0f} minutes. "
                     "Correctness is against the blind label window where a label exists.")
    else:
        lines.append("No timed session recorded for this suite.")
    lines.append("")
    (out / "summary.md").write_text("\n".join(lines))


def _pct(v) -> str:
    return "" if v in ("", None) else f"{float(v) * 100:.0f}%"


def _write_csv(path: Path, rows: list[dict], fields: list[str] | None = None) -> None:
    fields = fields or (list(rows[0].keys()) if rows else ["empty"])
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


# --------------------------------------------------------------------------- entry points

def score_cases(cases: list[Case], cfg: Config, primary: str = "first", baseline_dir: Path = BASELINE_DIR,
                transplant_dir: Path = TRANSPLANT_DIR) -> tuple[list[dict], list[str]]:
    rows, notes = [], []
    n_models = n_transplant = n_labels = 0
    for case in cases:
        pre = prepare(case)
        tstatus, causal = transplant_result(case.pair_id, transplant_dir)
        recs = model_results(case.pair_id, baseline_dir)
        n_models += bool(recs)
        n_transplant += tstatus not in ("missing", "unreadable", "not graded")
        n_labels += case.window is not None
        rows += score_forkpoint(pre, cfg, tstatus, causal)
        rows += score_models(pre, recs, tstatus, causal, primary)
    n = len(cases)
    if n_labels < n:
        notes.append(f"labels: {n_labels} of {n} pairs have a blind label; step accuracy is blank for the rest")
    if n_models < n:
        notes.append(f"model baselines: {n_models} of {n} pairs have results under {baseline_dir}")
    if n_transplant < n:
        notes.append(f"transplant: {n_transplant} of {n} pairs have graded results under {transplant_dir}")
    return rows, notes


def run(args) -> None:
    from .diffcmd import blind_guard
    suite = args.suite
    labels = read_labels(Path(args.labels) if args.labels else (LABELS if suite == DEV_SUITE else HELDOUT_LABELS))
    roles = {"accuracy", "pilot"} if args.role == "all" else {args.role}
    if suite == HELDOUT_SUITE:
        cases, notes = heldout_cases(labels, roles, args.all_partners)
    else:
        cases, notes = dev_cases_all(labels), []
    if not cases:
        print("score: nothing to score. " + " ".join(notes), file=sys.stderr)
        sys.exit(3)
    by_id = {p.id: p for p in all_pairs(suite)}
    try:
        blind_guard(by_id[cases[0].pair_id])
    except SystemExit as e:
        print(e, file=sys.stderr)
        sys.exit(3)
    cfg, cfg_note = load_config(Path(args.config) if args.config else FIT_CONFIG)
    if cfg_note.startswith("PRIORS"):
        notes.append(cfg_note)
    rows, more = score_cases(cases, cfg, args.primary)
    notes += more
    from .session import sessions
    # timing-pilot sessions are summarised on their own (scripts/score_pilot.py), not mixed with the labelling sessions
    pilot_csv = REPO / "data" / "pilot_assignment.csv"
    pilot = {r["pair"] for r in csv.DictReader(open(pilot_csv))} if pilot_csv.exists() else set()
    timing = timing_rows(suite, labels, [s for s in sessions() if s["pair"] not in pilot], by_id)
    summary = summarize(rows, args.primary)
    meta = {"suite": suite, "run_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "repo_rev": repo_rev(), "config_note": cfg_note, "config": json.loads(cfg.to_json()), "primary": args.primary,
            "n_cases": len(cases), "roles": ", ".join(f"{r}: {sum(c.role == r for c in cases)}" for r in sorted({c.role for c in cases})),
            "cap_s": CAP_S, "notes": notes}
    out = Path(args.out) if args.out else SCORE_DIR / suite
    write_outputs(out, rows, summary, timing, timing_summary(timing), notes, meta)
    head = [s for s in summary if s["headline"]]
    print(f"scored {len(cases)} pair(s) of suite {suite}; {len(rows)} rows; {len(head)} headline methods.")
    for n in notes:
        print("note:", n)
    print(f"wrote {out}/per_pair.csv, summary.csv, timing.csv, sessions_scored.csv, summary.md")
