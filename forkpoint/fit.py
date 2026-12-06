"""Fit Forkpoint's ranking weights and `k` on the development labels, then freeze them.

The objective is the top-3 hit rate against the label windows (docs/protocol.md, Terms), with the
top-1 rate as the first tie-break and the number of parameters moved away from the priors in
`config.py` as the second, so that seven labels cannot pull the configuration far. The search is a
deterministic coordinate descent over small fixed grids. Leave-one-failing-run-out cross-validation
is reported next to the in-sample rate, so that overfitting is visible. The same labels score the
proposal-strict configuration and the ablations.

    python3 -m forkpoint fit [--labels data/labels.csv] [--out results/fit] [--unit pair|run]

Nothing here is run on held-out data.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path

from .align import Alignment, align, text_diff
from .candidates import PatchDiff, candidates, compare_patches
from .config import DEFAULT_WEIGHTS, GROUP, SIGNALS, Config
from .rank import Ranked, rank
from .runs import DEV_SUITE, REPO, Pair, all_pairs
from .session import LABELS, repo_rev
from .signature import Signature, load_trace, signatures
from .stats import Proportion
from .trace import Trace

FIT_DIR = REPO / "results" / "fit"
N_DEV_RUNS = 7

WEIGHT_GRID = (0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0)
K_GRID = (2, 3, 4, 5, 7, 10)
BONUS_GRID = (0.0, 1.0, 1.5, 2.0, 3.0)
MAX_SWEEPS = 6

# the proposal's design, Section 5, without the additions made during the build (plan, change 10)
STRICT = {"weights": {"edit_differs": 0.0, "unmatched_later": 0.0}, "min_gap": 1, "test_file_factor": 1.0}


# --------------------------------------------------------------------------- cases

@dataclass
class Case:
    """One pair with everything the ranking needs, plus its label window when one exists."""
    pair_id: str
    suite: str
    task: int
    fail_key: str
    pass_run: str
    fail_run: str
    passing: Trace
    failing: Trace
    pass_patch: str
    fail_patch: str
    window: tuple[int, int] | None = None
    label_step: int | None = None
    label_cause: str | None = None
    role: str = "accuracy"


@dataclass
class Prepared:
    """The config-independent part of a diagnosis, computed once per case."""
    case: Case
    sp: list[Signature]
    sf: list[Signature]
    nw: Alignment
    text: Alignment
    patches: PatchDiff

    @property
    def targets(self) -> dict[int, tuple[str, ...]]:
        return {s.n: s.targets for s in self.sf}


def prepare(case: Case) -> Prepared:
    sp, sf = signatures(case.passing), signatures(case.failing)
    return Prepared(case, sp, sf, align(sp, sf), text_diff(case.passing.steps, case.failing.steps),
                    compare_patches(case.pass_patch, case.fail_patch))


def evaluate_full(pre: Prepared, cfg: Config) -> tuple[list, list[Ranked]]:
    """(candidates, ranked steps) of one case under one configuration."""
    alignment = pre.text if cfg.method == "textdiff" else pre.nw
    cands = candidates(pre.case.passing, pre.case.failing, pre.sp, pre.sf, alignment, pre.patches, cfg)
    return cands, rank(cands, pre.patches.differing, cfg)


def evaluate(pre: Prepared, cfg: Config) -> list[Ranked]:
    return evaluate_full(pre, cfg)[1]


def hit(ranked: list[Ranked], window: tuple[int, int] | None, top: int) -> bool | None:
    if window is None:
        return None
    lo, hi = window
    return any(lo <= r.step <= hi for r in ranked[:top])


def label_rank(ranked: list[Ranked], window: tuple[int, int] | None) -> int | None:
    """1-based position of the first ranked step inside the window, or None."""
    if window is None:
        return None
    lo, hi = window
    for i, r in enumerate(ranked, 1):
        if lo <= r.step <= hi:
            return i
    return None


def case_from_pair(pair: Pair, label: dict | None, role: str = "accuracy") -> Case:
    def patch(tr) -> str:
        return tr.patch_path.read_text(errors="replace") if tr.patch_path else ""
    window = step = cause = None
    if label:
        window = (int(label["window_lo"]), int(label["window_hi"]))
        step, cause = int(label["step"]), label["cause"]
    return Case(pair.id, pair.suite, pair.task, pair.failing.key, pair.passing.run, pair.failing.run,
                load_trace(pair.passing.trace_path), load_trace(pair.failing.trace_path),
                patch(pair.passing), patch(pair.failing), window, step, cause, role)


def read_labels(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    with open(path, newline="") as fh:
        return {r["fail_trace"]: r for r in csv.DictReader(fh)}


def dev_cases(labels: dict[str, dict]) -> list[Case]:
    """Every development pair whose failing run has a label."""
    return [case_from_pair(p, labels[p.failing.key]) for p in all_pairs(DEV_SUITE) if p.failing.key in labels]


# --------------------------------------------------------------------------- objective

def n_changes(cfg: Config, base: Config | None = None) -> int:
    base = base or Config()
    n = sum(cfg.weight(k) != base.weight(k) for k in GROUP)
    n += (cfg.k != base.k) + (cfg.patch_bonus != base.patch_bonus)
    return n


def rates(pres: list[Prepared], cfg: Config, unit: str = "pair") -> tuple[float, float, int]:
    """(top-3 rate, top-1 rate, n) over the labelled cases, per pair or averaged per failing run."""
    labelled = [p for p in pres if p.case.window is not None]
    if not labelled:
        return 0.0, 0.0, 0
    if unit == "pair":
        h3 = h1 = 0
        for p in labelled:
            r = evaluate(p, cfg)
            h3 += bool(hit(r, p.case.window, 3))
            h1 += bool(hit(r, p.case.window, 1))
        return h3 / len(labelled), h1 / len(labelled), len(labelled)
    by_run: dict[str, list[tuple[bool, bool]]] = {}
    for p in labelled:
        r = evaluate(p, cfg)
        by_run.setdefault(p.case.fail_key, []).append((bool(hit(r, p.case.window, 3)), bool(hit(r, p.case.window, 1))))
    r3 = sum(sum(h for h, _ in v) / len(v) for v in by_run.values()) / len(by_run)
    r1 = sum(sum(h for _, h in v) / len(v) for v in by_run.values()) / len(by_run)
    return r3, r1, len(by_run)


def objective(pres: list[Prepared], cfg: Config, unit: str) -> tuple[float, float, int]:
    r3, r1, _ = rates(pres, cfg, unit)
    return (r3, r1, -n_changes(cfg))


# --------------------------------------------------------------------------- search

def _set(cfg: Config, name: str, value) -> Config:
    if name == "k":
        return replace(cfg, k=int(value))
    if name == "patch_bonus":
        return replace(cfg, patch_bonus=float(value))
    return replace(cfg, weights={**cfg.weights, name: float(value)})


def _get(cfg: Config, name: str):
    if name == "k":
        return cfg.k
    if name == "patch_bonus":
        return cfg.patch_bonus
    return cfg.weight(name)


PARAMS = [("k", K_GRID), ("patch_bonus", BONUS_GRID)] + [(kind, WEIGHT_GRID) for kind in GROUP]


@dataclass
class FitResult:
    config: Config
    objective: tuple
    sweeps: int
    evaluations: int
    trail: list[dict]


def fit(pres: list[Prepared], start: Config | None = None, unit: str = "pair",
        max_moves: int | None = None) -> FitResult:
    """Coordinate descent from the priors. Ties keep the value closest to the priors.

    `max_moves` caps how many parameters may differ from the priors (k and patch_bonus count as one
    each); a trial that would exceed it is skipped. None means unlimited.
    """
    cfg = start or Config()
    best = objective(pres, cfg, unit)
    evals, trail = 1, []
    for sweep in range(1, MAX_SWEEPS + 1):
        changed = False
        for name, grid in PARAMS:
            current = _get(cfg, name)
            for value in grid:
                if value == current:
                    continue
                trial = _set(cfg, name, value)
                if max_moves is not None and n_changes(trial) > max_moves:
                    continue
                score = objective(pres, trial, unit)
                evals += 1
                if score > best:
                    trail.append({"sweep": sweep, "param": name, "from": current, "to": value,
                                  "top3": score[0], "top1": score[1], "changes": -score[2]})
                    cfg, best, current, changed = trial, score, value, True
        if not changed:
            return FitResult(cfg, best, sweep, evals, trail)
    return FitResult(cfg, best, MAX_SWEEPS, evals, trail)


def cross_validate(pres: list[Prepared], unit: str = "pair", max_moves: int | None = None) -> dict:
    """Leave one failing run out: fit on the others, score the left-out run's pairs."""
    labelled = [p for p in pres if p.case.window is not None]
    keys = sorted({p.case.fail_key for p in labelled})
    h3 = h1 = n = 0
    per_run = []
    for key in keys:
        train = [p for p in labelled if p.case.fail_key != key]
        test = [p for p in labelled if p.case.fail_key == key]
        cfg = fit(train, unit=unit, max_moves=max_moves).config
        hits3 = sum(bool(hit(evaluate(p, cfg), p.case.window, 3)) for p in test)
        hits1 = sum(bool(hit(evaluate(p, cfg), p.case.window, 1)) for p in test)
        h3, h1, n = h3 + hits3, h1 + hits1, n + len(test)
        per_run.append({"fail_key": key, "n_pairs": len(test), "cv_top3_hits": hits3, "cv_top1_hits": hits1,
                        "cv_k": cfg.k, "cv_changes": n_changes(cfg)})
    return {"top3": Proportion(h3, n), "top1": Proportion(h1, n), "folds": len(keys), "per_run": per_run}


# --------------------------------------------------------------------------- ablations

def strict(cfg: Config) -> Config:
    return replace(cfg, weights={**cfg.weights, **STRICT["weights"]}, min_gap=STRICT["min_gap"],
                   test_file_factor=STRICT["test_file_factor"])


def variants(fitted: Config) -> list[tuple[str, Config]]:
    """Named configurations scored on the same labels: the fit, the priors, and the ablations."""
    out = [("fitted", fitted), ("priors", Config()), ("fitted+proposal-strict", strict(fitted)),
           ("priors+proposal-strict", strict(Config())), ("fitted textdiff", replace(fitted, method="textdiff"))]
    out += [(f"fitted without {g}", fitted.without(g)) for g in SIGNALS]
    out += [(f"fitted rule={r}", replace(fitted, rule=r)) for r in ("sum", "earliest")]
    return out


def table(pres: list[Prepared], fitted: Config, unit: str, cv: dict | None) -> list[dict]:
    rows = []
    labelled = [p for p in pres if p.case.window is not None]
    for name, cfg in variants(fitted):
        r3, r1, n = rates(pres, cfg, unit)
        ranks = [label_rank(evaluate(p, cfg), p.case.window) for p in labelled]
        found = [r for r in ranks if r is not None]
        n_cands = [len(evaluate(p, cfg)) for p in labelled]
        row = {"variant": name, "unit": unit, "n": n, "n_pairs": len(labelled),
               "top3_rate": round(r3, 4), "top1_rate": round(r1, 4),
               "top3_hits": sum(bool(hit(evaluate(p, cfg), p.case.window, 3)) for p in labelled),
               "top1_hits": sum(bool(hit(evaluate(p, cfg), p.case.window, 1)) for p in labelled),
               "label_found": len(found), "mean_label_rank": round(sum(found) / len(found), 2) if found else "",
               "mean_ranked_steps": round(sum(n_cands) / len(n_cands), 1) if n_cands else "",
               "k": cfg.k, "patch_bonus": cfg.patch_bonus, "method": cfg.method, "rule": cfg.rule,
               "signals": "+".join(cfg.signals), "changes_from_priors": n_changes(cfg),
               "cv_n": "", "cv_top3_hits": "", "cv_top3_rate": "", "cv_top3_lo": "", "cv_top3_hi": "",
               "cv_top1_hits": "", "cv_top1_rate": "", "cv_top1_lo": "", "cv_top1_hi": ""}
        if name == "fitted" and cv:
            ci3, ci1 = cv["top3"].wilson(), cv["top1"].wilson()
            row.update(cv_n=cv["top3"].n, cv_top3_hits=cv["top3"].hits, cv_top3_rate=round(cv["top3"].rate, 4),
                       cv_top3_lo=round(ci3[0], 4), cv_top3_hi=round(ci3[1], 4), cv_top1_hits=cv["top1"].hits,
                       cv_top1_rate=round(cv["top1"].rate, 4), cv_top1_lo=round(ci1[0], 4), cv_top1_hi=round(ci1[1], 4))
        rows.append(row)
    return rows


def per_run_table(pres: list[Prepared], fitted: Config, cv: dict | None) -> list[dict]:
    by_run: dict[str, list[Prepared]] = {}
    for p in pres:
        if p.case.window is not None:
            by_run.setdefault(p.case.fail_key, []).append(p)
    cv_rows = {r["fail_key"]: r for r in (cv["per_run"] if cv else [])}
    rows = []
    for key in sorted(by_run):
        ps = by_run[key]
        ranks = [label_rank(evaluate(p, fitted), p.case.window) for p in ps]
        c = ps[0].case
        rows.append({"fail_key": key, "cause": c.label_cause, "label_step": c.label_step,
                     "window": f"{c.window[0]}-{c.window[1]}", "n_pairs": len(ps),
                     "top3_hits": sum(1 for r in ranks if r is not None and r <= 3),
                     "top1_hits": sum(1 for r in ranks if r == 1),
                     "label_ranks": ";".join("-" if r is None else str(r) for r in ranks),
                     "cv_top3_hits": cv_rows.get(key, {}).get("cv_top3_hits", "")})
    return rows


# --------------------------------------------------------------------------- report

def write_report(out: Path, res: FitResult, rows: list[dict], runs: list[dict], cv: dict | None, unit: str,
                 n_labels: int, seconds: float, labels_path: Path, max_moves: int | None = None) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "config.json").write_text(res.config.to_json() + "\n")
    with open(out / "table.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    with open(out / "per_run.csv", "w", newline="") as fh:
        if runs:
            w = csv.DictWriter(fh, fieldnames=list(runs[0].keys()))
            w.writeheader()
            w.writerows(runs)
    fitted = next(r for r in rows if r["variant"] == "fitted")
    priors = next(r for r in rows if r["variant"] == "priors")
    lines = [f"# Fit on the development labels", "",
             f"Run {dt.datetime.now().astimezone().isoformat(timespec='seconds')} on commit {repo_rev()}; "
             f"labels from `{labels_path.relative_to(REPO) if labels_path.is_relative_to(REPO) else labels_path}` "
             f"({n_labels} failing runs, {fitted['n_pairs']} pairs); unit = {unit}; {seconds:.1f} s.", "",
             "## Result", "",
             f"- Top-3 rate: priors {priors['top3_rate']:.2f} -> fitted {fitted['top3_rate']:.2f} "
             f"({fitted['top3_hits']}/{fitted['n_pairs']} pairs). Top-1: {priors['top1_rate']:.2f} -> {fitted['top1_rate']:.2f}.",
             f"- Parameters moved from the priors: {fitted['changes_from_priors']} "
             f"(k = {res.config.k}, patch_bonus = {res.config.patch_bonus}); {res.sweeps} sweep(s), {res.evaluations} evaluations; "
             f"at most {'unlimited' if max_moves is None else max_moves} parameter(s) allowed to move."]
    if cv:
        ci = cv["top3"].wilson()
        lines.append(f"- Leave-one-failing-run-out CV top-3 rate: {cv['top3'].rate:.2f} "
                     f"({cv['top3'].hits}/{cv['top3'].n} pairs; Wilson 95% {ci[0]:.2f}-{ci[1]:.2f}), "
                     f"top-1 {cv['top1'].rate:.2f}. The gap to the in-sample rate is the overfit.")
    lines += ["", "## Weights", "", "| kind | prior | fitted |", "|---|---|---|"]
    for kind in GROUP:
        lines.append(f"| {kind} | {DEFAULT_WEIGHTS[kind]} | {res.config.weight(kind)} |")
    lines += ["", "## Search trail", ""]
    lines += [f"- sweep {t['sweep']}: {t['param']} {t['from']} -> {t['to']} (top3 {t['top3']:.2f}, top1 {t['top1']:.2f})"
              for t in res.trail] or ["- no parameter changed: the priors are already optimal on these labels"]
    lines += ["", "## Variants on the same labels", "",
              "| variant | top-3 | top-1 | hits | mean label rank | ranked steps | changes |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['variant']} | {r['top3_rate']:.2f} | {r['top1_rate']:.2f} | {r['top3_hits']}/{r['n_pairs']} "
                     f"| {r['mean_label_rank'] or '-'} | {r['mean_ranked_steps']} | {r['changes_from_priors']} |")
    lines += ["", "## Per failing run (fitted configuration)", "",
              "| failing run | cause | label window | pairs | top-3 hits | label ranks | CV top-3 hits |", "|---|---|---|---|---|---|---|"]
    for r in runs:
        lines.append(f"| {r['fail_key']} | {r['cause']} | {r['window']} | {r['n_pairs']} | {r['top3_hits']} "
                     f"| {r['label_ranks']} | {r['cv_top3_hits']} |")
    lines += ["", "Grids: weights " + ", ".join(str(v) for v in WEIGHT_GRID) + f"; k {', '.join(map(str, K_GRID))}; "
              f"patch_bonus {', '.join(map(str, BONUS_GRID))}. Objective: top-3 rate, then top-1 rate, then fewest "
              "parameters moved from the priors.", ""]
    (out / "report.md").write_text("\n".join(lines))


def run_fit(cases: list[Case], out: Path, unit: str = "pair", labels_path: Path = LABELS, do_cv: bool = True,
            max_moves: int | None = None) -> FitResult:
    t0 = time.perf_counter()
    pres = [prepare(c) for c in cases]
    res = fit(pres, unit=unit, max_moves=max_moves)
    cv = cross_validate(pres, unit, max_moves) if do_cv and len({p.case.fail_key for p in pres}) >= 2 else None
    rows = table(pres, res.config, unit, cv)
    runs = per_run_table(pres, res.config, cv)
    write_report(out, res, rows, runs, cv, unit, len({c.fail_key for c in cases if c.window}),
                 time.perf_counter() - t0, labels_path, max_moves)
    return res


def run(args) -> None:
    labels_path = Path(args.labels) if args.labels else LABELS
    labels = read_labels(labels_path)
    if len(labels) < N_DEV_RUNS and not args.allow_partial:
        print(f"fit: {len(labels)} of {N_DEV_RUNS} development failing runs are labelled in {labels_path}.\n"
              "The protocol fits on all seven. Finish the sessions, or pass --allow-partial.", file=sys.stderr)
        sys.exit(3)
    cases = dev_cases(labels)
    if not cases:
        print("fit: no development pair has a label", file=sys.stderr)
        sys.exit(3)
    out = Path(args.out) if args.out else FIT_DIR
    res = run_fit(cases, out, args.unit, labels_path, do_cv=not args.no_cv, max_moves=args.max_moves)
    rows = {r["variant"]: r for r in table([prepare(c) for c in cases], res.config, args.unit, None)}
    f, p = rows["fitted"], rows["priors"]
    print(f"fitted on {f['n_pairs']} pairs from {len(labels)} labelled failing runs: top-3 {p['top3_rate']:.2f} -> "
          f"{f['top3_rate']:.2f}, top-1 {p['top1_rate']:.2f} -> {f['top1_rate']:.2f}, "
          f"{f['changes_from_priors']} parameter(s) moved.")
    print(f"wrote {out / 'config.json'}, {out / 'table.csv'}, {out / 'per_run.csv'}, {out / 'report.md'}")
