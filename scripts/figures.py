#!/usr/bin/env python3
"""Draw the figures from the CSV files that `forkpoint score` and `forkpoint fit` write.

    .venv/bin/python scripts/figures.py [--score-dir results/score/a4] [--fit-dir results/fit]
                                        [--out results/figures]

Every figure is written as PNG and PDF. A figure whose data are missing is skipped with a printed
note. Rules: axes labelled with units, legible in print and in grayscale (hatches and markers, not
colour alone), fonts of at least 9 pt at the printed size. The headline figure is also exported at
poster size. Needs matplotlib (scripts/requirements.txt); nothing else outside the standard library.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
FAMILY_STYLE = {                       # hatch, marker, grey level: distinct without colour
    "forkpoint": ("", "o", "0.25"),
    "opus": ("//", "s", "0.55"),
    "fable": ("xx", "D", "0.75"),
    "haiku": ("..", "^", "0.9"),
}
PRINT = {"font.size": 10, "axes.labelsize": 10, "axes.titlesize": 11, "legend.fontsize": 9, "xtick.labelsize": 9,
         "ytick.labelsize": 9, "hatch.linewidth": 0.6}
POSTER = {"font.size": 26, "axes.labelsize": 28, "axes.titlesize": 30, "legend.fontsize": 24, "xtick.labelsize": 24,
          "ytick.labelsize": 24, "hatch.linewidth": 1.2, "lines.linewidth": 3}


def read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def f(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def style(method: str):
    return FAMILY_STYLE.get(method.split(":")[0], ("--", "x", "0.5"))


def label_of(method: str) -> str:
    fam, _, rest = method.partition(":")
    names = {"forkpoint": "Forkpoint", "opus": "Opus 5.5", "fable": "Fable 5.2", "haiku": "Haiku 5.5"}
    conds = {"B1": "failing trace only", "B2": "both traces", "B3": "condensed"}
    rest = conds.get(rest, rest)
    return names.get(fam, fam) + (f" ({rest})" if rest else "")


def save(fig, out: Path, name: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for ext in ("png", "pdf"):
        fig.savefig(out / f"{name}.{ext}", dpi=200, bbox_inches="tight")
    plt.close(fig)
    print(f"wrote {out / name}.png/.pdf")


def skip(name: str, why: str) -> None:
    print(f"skipped {name}: {why}")


# --------------------------------------------------------------------------- (a) top-3 by method

def fig_top3(summary: list[dict], out: Path, poster: bool = False) -> None:
    name = "top3_by_method" + ("_poster" if poster else "")
    rows = [r for r in summary if r.get("headline") == "1" and f(r.get("top3_rate")) is not None
            and r["method"] not in ("forkpoint:rule-sum", "forkpoint:rule-earliest")]
    if poster:   # the poster variant shows the pre-registered methods only; the signal-group and
                 # strictness ablations stay in the full figure and in summary.md
        rows = [r for r in rows if not r["method"].startswith("forkpoint:without-") and r["method"] != "forkpoint:strict"]
    if not rows:
        return skip(name, "no headline rows with a top-3 rate in summary.csv")
    rows.sort(key=lambda r: (f(r["top3_rate"]), r["method"]))
    with plt.rc_context(POSTER if poster else PRINT):
        fig, ax = plt.subplots(figsize=(16, 9) if poster else (6.5, 0.45 * len(rows) + 1.2))
        ys = range(len(rows))
        for y, r in zip(ys, rows):
            rate, lo, hi = f(r["top3_rate"]) * 100, f(r["top3_lo"]) * 100, f(r["top3_hi"]) * 100
            hatch, _, grey = style(r["method"])
            ax.barh(y, rate, color=grey, edgecolor="black", hatch=hatch, height=0.7)
            ax.errorbar(rate, y, xerr=[[rate - lo], [hi - rate]], fmt="none", ecolor="black", capsize=4 if poster else 3)
            if poster:   # n is constant on the poster (in the heading); show the median list-price cost instead
                c = f(r.get("median_cost_usd"))
                tag = "$0 per pair" if not c else (f"${c:.2f} per pair" if c >= 0.01 else f"${c:.3f} per pair")
            else:
                tag = f"n={r['top3_n']}"
            ax.text(min(hi + 2, 96), y, tag, va="center", fontsize=plt.rcParams["font.size"] * 0.8)
        ax.set_yticks(list(ys))
        ax.set_yticklabels([label_of(r["method"]) for r in rows])
        ax.set_xlim(0, 105)
        ax.set_xlabel("Decisive step in the top 3 (% of held-out pairs, Wilson 95% interval; dotted line: the 70% claim)")
        ax.axvline(70, color="black", linestyle=":", linewidth=1)
        ax.grid(axis="x", linewidth=0.4, alpha=0.6)
        ax.set_axisbelow(True)
        save(fig, out, name)


# --------------------------------------------------------------------------- (b) accuracy vs cost

def fig_cost(summary: list[dict], out: Path, poster: bool = False) -> None:
    name = "accuracy_vs_cost" + ("_poster" if poster else "")
    rows = [r for r in summary if r.get("headline") == "1" and f(r.get("top3_rate")) is not None
            and (r["method"] == "forkpoint" or r.get("family") in ("opus", "fable", "haiku"))]
    if not rows:
        return skip(name, "no headline rows with a top-3 rate")
    floor = 1e-3
    with plt.rc_context(POSTER if poster else PRINT):
        fig, ax = plt.subplots(figsize=(12, 7) if poster else (6.5, 4.2))
        seen = set()
        for r in rows:
            cost = f(r.get("median_cost_usd"), 0.0) or 0.0
            x = max(cost, floor)
            rate, lo, hi = f(r["top3_rate"]) * 100, f(r["top3_lo"]) * 100, f(r["top3_hi"]) * 100
            _, marker, grey = style(r["method"])
            fam = r["method"].split(":")[0]
            ax.errorbar(x, rate, yerr=[[rate - lo], [hi - rate]], fmt=marker, color="black", mfc=grey,
                        ms=16 if poster else 8, capsize=6 if poster else 3,
                        label=fam.capitalize() if fam not in seen else None)
            seen.add(fam)
            ax.annotate(label_of(r["method"]).replace(" (", "\n("), (x, rate), textcoords="offset points",
                        xytext=(10, 6) if poster else (6, 4), fontsize=20 if poster else 8)
        ax.set_xscale("log")
        ax.set_xlabel("Median cost per diagnosis (USD, log scale)" if poster else
                      "Median cost per diagnosis (USD, log scale; Forkpoint = $0, drawn at the left edge)")
        ax.set_ylabel("Decisive step in the top 3 (% of pairs)")
        ax.set_ylim(0, 105)
        ax.grid(linewidth=0.8 if poster else 0.4, alpha=0.6)
        ax.legend(loc="lower right")
        if poster:
            fig.tight_layout()
        save(fig, out, name)


# --------------------------------------------------------------------------- (c) tokens per condition

def fig_tokens(per_pair: list[dict], out: Path) -> None:
    name = "input_tokens_by_condition"
    rows = [r for r in per_pair if r.get("aggregation") == "sample" and f(r.get("input_tokens"))]
    if not rows:
        return skip(name, "no model sample rows with input tokens in per_pair.csv")
    groups: dict[str, list[float]] = {}
    for r in rows:
        groups.setdefault(f"{r['model']}:{r['condition']}", []).append(f(r["input_tokens"]) / 1000)
    keys = sorted(groups, key=lambda k: (k.split(":")[1], k.split(":")[0]))
    with plt.rc_context(PRINT):
        fig, ax = plt.subplots(figsize=(6.5, 4))
        bp = ax.boxplot([groups[k] for k in keys], patch_artist=True, widths=0.6)
        for patch, k in zip(bp["boxes"], keys):
            hatch, _, grey = style(k)
            patch.set(facecolor=grey, hatch=hatch, edgecolor="black")
        for med in bp["medians"]:
            med.set(color="black", linewidth=1.5)
        ax.set_xticks(range(1, len(keys) + 1))
        ax.set_xticklabels([label_of(k).replace(" (", "\n(") for k in keys], fontsize=8)
        ax.set_ylabel("Billed input tokens per call (thousands)")
        ax.set_title("Headless CLI bills the prompt twice (cache write + read)", fontsize=9)
        ax.set_yscale("log")
        ax.grid(axis="y", linewidth=0.4, alpha=0.6)
        ax.set_axisbelow(True)
        save(fig, out, name)


# --------------------------------------------------------------------------- (d) time per condition

def fig_time(sessions: list[dict], timing: list[dict], out: Path, cap_min: float = 10.0) -> None:
    name = "time_by_condition"
    if not sessions:
        return skip(name, "no rows in sessions_scored.csv")
    conds = sorted({r["condition"] for r in sessions})
    med = {t["condition"]: t for t in timing}
    with plt.rc_context(PRINT):
        fig, ax = plt.subplots(figsize=(6.5, 4))
        for i, c in enumerate(conds):
            rs = [r for r in sessions if r["condition"] == c]
            xs = [i + (j - (len(rs) - 1) / 2) * 0.08 for j in range(len(rs))]
            for x, r in zip(xs, rs):
                capped = r.get("capped") == "1"
                m = min(f(r["minutes"], 0.0), cap_min)
                correct = r.get("correct")
                mfc = "black" if correct == "1" else ("white" if correct == "0" else "0.6")
                ax.plot(x, m, marker="^" if capped else "o", color="black", mfc=mfc, ms=8, linestyle="none")
            t = med.get(c)
            if t and t.get("median_minutes") not in ("", None):
                y = f(t["median_minutes"])
                ax.hlines(y, i - 0.3, i + 0.3, color="black", linestyle="--" if t.get("median_censored") == "1" else "-",
                          linewidth=1.5)
                ax.text(i + 0.32, y, (">= " if t.get("median_censored") == "1" else "") + f"{y:.1f}", va="center", fontsize=8)
        ax.axhline(cap_min, color="black", linestyle=":", linewidth=1)
        ax.text(len(conds) - 0.5, cap_min + 0.15, f"{cap_min:.0f}-minute cap", ha="right", fontsize=8)
        ax.set_xticks(range(len(conds)))
        ax.set_xticklabels(conds)
        ax.set_ylabel("Time to answer (minutes; triangles reached the cap)")
        ax.set_ylim(0, cap_min + 1.2)
        ax.set_xlim(-0.6, len(conds) - 0.4)
        ax.plot([], [], "o", color="black", mfc="black", label="correct")
        ax.plot([], [], "o", color="black", mfc="white", label="incorrect")
        ax.plot([], [], "o", color="black", mfc="0.6", label="no label")
        ax.plot([], [], "k--", label="median (censored)")
        ax.legend(loc="lower right", ncol=2)
        ax.grid(axis="y", linewidth=0.4, alpha=0.6)
        save(fig, out, name)


# --------------------------------------------------------------------------- (e) development ablations

def fig_ablation(table: list[dict], out: Path) -> None:
    name = "development_ablations"
    rows = [r for r in table if f(r.get("top3_rate")) is not None]
    if not rows:
        return skip(name, "no rows in results/fit/table.csv")
    with plt.rc_context(PRINT):
        fig, ax = plt.subplots(figsize=(6.5, 0.4 * len(rows) + 1.5))
        ys = list(range(len(rows)))
        h = 0.38
        ax.barh([y + h / 2 for y in ys], [f(r["top3_rate"]) * 100 for r in rows], height=h, color="0.35",
                edgecolor="black", label="top-3")
        ax.barh([y - h / 2 for y in ys], [f(r["top1_rate"]) * 100 for r in rows], height=h, color="0.85",
                edgecolor="black", hatch="//", label="top-1")
        for y, r in zip(ys, rows):
            if r.get("cv_top3_rate") not in ("", None):
                ax.plot(f(r["cv_top3_rate"]) * 100, y + h / 2, marker="D", color="black", mfc="white", ms=7,
                        label="top-3, leave-one-run-out CV")
        ax.set_yticks(ys)
        ax.set_yticklabels([r["variant"] for r in rows])
        ax.invert_yaxis()
        n = rows[0].get("n_pairs", "")
        ax.set_xlabel(f"Hit rate on the development pairs (%, n = {n} pairs)")
        ax.set_xlim(0, 105)
        ax.grid(axis="x", linewidth=0.4, alpha=0.6)
        ax.set_axisbelow(True)
        handles, labels = ax.get_legend_handles_labels()
        uniq = dict(zip(labels, handles))
        ax.legend(uniq.values(), uniq.keys(), loc="lower right")
        save(fig, out, name)


# --------------------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--score-dir", default=str(REPO / "results" / "score" / "a4"))
    ap.add_argument("--fit-dir", default=str(REPO / "results" / "fit"))
    ap.add_argument("--out", default=str(REPO / "results" / "figures"))
    args = ap.parse_args(argv)
    score, fit_dir, out = Path(args.score_dir), Path(args.fit_dir), Path(args.out)
    summary, per_pair = read(score / "summary.csv"), read(score / "per_pair.csv")
    sessions, timing, table = read(score / "sessions_scored.csv"), read(score / "timing.csv"), read(fit_dir / "table.csv")
    fig_top3(summary, out)
    fig_top3(summary, out, poster=True)
    fig_cost(summary, out)
    fig_cost(summary, out, poster=True)
    fig_tokens(per_pair, out)
    fig_time(sessions, timing, out)
    fig_ablation(table, out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
