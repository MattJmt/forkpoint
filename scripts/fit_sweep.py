#!/usr/bin/env python3
"""Fit the ranking under a cap on the number of parameters moved, for several caps and both scoring
units, and tabulate in-sample against leave-one-run-out cross-validated rates.

    python3 scripts/fit_sweep.py [--out results/fit/sweep] [--labels data/labels.csv]

Each fit goes to <out>/<unit>_max<N>/ (the usual config.json, table.csv, per_run.csv, report.md);
<out>/summary.md has one row per fit. Deterministic; standard library only. Reads only the
development labels; nothing from the held-out set.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from forkpoint.config import GROUP, Config  # noqa: E402
from forkpoint.fit import LABELS, dev_cases, read_labels, run_fit  # noqa: E402
from forkpoint.session import repo_rev  # noqa: E402

CAPS = (1, 2, 3, 4, None)
UNITS = ("pair", "run")


def pct(v) -> str:
    return "" if v in ("", None) else f"{float(v) * 100:.0f}%"


def moved(cfg: Config) -> str:
    base = Config()
    parts = [f"k={cfg.k}"] if cfg.k != base.k else []
    if cfg.patch_bonus != base.patch_bonus:
        parts.append(f"patch_bonus={cfg.patch_bonus}")
    parts += [f"{kind}={cfg.weight(kind)}" for kind in GROUP if cfg.weight(kind) != base.weight(kind)]
    return ", ".join(parts) or "none (priors)"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(REPO / "results" / "fit" / "sweep"))
    ap.add_argument("--labels", default=str(LABELS))
    args = ap.parse_args(argv)
    labels_path, out = Path(args.labels), Path(args.out)
    labels = read_labels(labels_path)
    cases = dev_cases(labels)
    if not cases:
        print(f"no labelled development pair in {labels_path}", file=sys.stderr)
        return 3
    rows = []
    for unit in UNITS:
        for cap in CAPS:
            folder = out / f"{unit}_max{'inf' if cap is None else cap}"
            run_fit(cases, folder, unit, labels_path, do_cv=True, max_moves=cap)
            with open(folder / "table.csv", newline="") as fh:
                fitted = next(csv.DictReader(fh))
            cfg = Config.load(folder / "config.json")
            rows.append({"max_moves": "unlimited" if cap is None else cap, "unit": unit, **fitted, "moved": moved(cfg),
                         "folder": str(folder.relative_to(REPO))})
            print(f"{unit:>4} max={'inf' if cap is None else cap}: in-sample top-3 {fitted['top3_rate']} top-1 {fitted['top1_rate']}; "
                  f"CV top-3 {fitted['cv_top3_rate']} top-1 {fitted['cv_top1_rate']}; moved {fitted['changes_from_priors']}")
    with open(out / "summary.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    n_runs, n_pairs = len(labels), rows[0]["n_pairs"]
    lines = ["# Fit sweep: how many parameters may move", "",
             f"Commit {repo_rev()}; labels `{labels_path.relative_to(REPO) if labels_path.is_relative_to(REPO) else labels_path}` "
             f"({n_runs} failing runs, {n_pairs} pairs). In-sample rates are on all pairs; CV is leave-one-failing-run-out "
             f"({n_runs} folds), each fold refitted under the same cap. Intervals are Wilson 95%.", "",
             "| max moves | unit | in-sample top-3 | in-sample top-1 | CV top-3 (95% CI) | CV top-1 (95% CI) | moved | fitted values |",
             "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['max_moves']} | {r['unit']} | {pct(r['top3_rate'])} ({r['top3_hits']}/{r['n_pairs']}) "
                     f"| {pct(r['top1_rate'])} ({r['top1_hits']}/{r['n_pairs']}) "
                     f"| {pct(r['cv_top3_rate'])} ({r['cv_top3_hits']}/{r['cv_n']}; {pct(r['cv_top3_lo'])}-{pct(r['cv_top3_hi'])}) "
                     f"| {pct(r['cv_top1_rate'])} ({r['cv_top1_hits']}/{r['cv_n']}; {pct(r['cv_top1_lo'])}-{pct(r['cv_top1_hi'])}) "
                     f"| {r['changes_from_priors']} | {r['moved']} |")
    lines += ["", "`unit = run` averages the hit rate over the pairs of each failing run before averaging over runs, so a "
              "failing run with many passing partners does not dominate; the in-sample columns then show that per-run "
              "average, while the CV columns count pairs. Each row's full report is in its folder (`folder` column of summary.csv).", ""]
    (out / "summary.md").write_text("\n".join(lines))
    print(f"wrote {out / 'summary.md'} and summary.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
