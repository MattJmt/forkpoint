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
POSTER = {"font.size": 30, "axes.labelsize": 29, "axes.titlesize": 32, "legend.fontsize": 27, "xtick.labelsize": 28,
          "ytick.labelsize": 33, "hatch.linewidth": 1.6, "lines.linewidth": 3, "font.family": "sans-serif",
          "font.sans-serif": ["Noto Sans", "DejaVu Sans"], "axes.edgecolor": "#191919", "xtick.color": "#191919",
          "ytick.color": "#191919", "axes.labelcolor": "#191919", "text.color": "#191919"}
# Poster colour theme (checked with the dataviz palette validator: teal vs orange CVD dE 10.6, normal-vision 25;
# grey is the de-emphasis neutral for ablations, not an identity colour). Hatches keep the bars apart in grayscale.
FP, FP_INK = "#0c8d9e", "#1F4E5F"            # Forkpoint accent (marks) and its ink (text, hatch lines)
CLAUDE, CLAUDE_INK = "#D97757", "#8F4426"    # Anthropic orange for the Claude models
GREY, GREY_INK = "#a6a6a6", "#5f5f5f"        # Forkpoint ablations and the plain text diff
TEXT, GRID = "#191919", "#d9d9d9"
POSTER_FAMILY = {"forkpoint": (FP, FP_INK, ""), "opus": (CLAUDE, CLAUDE_INK, "//"),
                 "fable": (CLAUDE, CLAUDE_INK, "xx"), "haiku": (CLAUDE, CLAUDE_INK, "..")}
POSTER_LABEL = {"forkpoint": "Forkpoint (alignment)", "forkpoint:textdiff": "Forkpoint (line diff)",
                "forkpoint:priors": "Forkpoint, unfitted weights", "trivial:last3": "Always the last three steps"}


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


def poster_style(method: str):
    """(fill, ink, hatch) on the poster: Forkpoint teal, Claude orange with one hatch per model, ablations grey."""
    fam, _, rest = method.partition(":")
    if method == "forkpoint:textdiff":          # still Forkpoint: teal, hatched to tell the alignment apart
        return FP, "#ffffff", "//"
    if fam == "trivial":                        # a guess with no tool (blog only): dark grey
        return GREY_INK, GREY_INK, ""
    if fam == "forkpoint" and rest:
        return GREY, GREY_INK, ""
    return POSTER_FAMILY.get(fam, (GREY, GREY_INK, ""))


def label_of(method: str, poster: bool = False) -> str:
    if poster and method in POSTER_LABEL:
        return POSTER_LABEL[method]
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
        fig, ax = plt.subplots(figsize=(16, 9.2) if poster else (6.5, 0.45 * len(rows) + 1.2))
        ys = range(len(rows))
        for y, r in zip(ys, rows):
            rate, lo, hi = f(r["top3_rate"]) * 100, f(r["top3_lo"]) * 100, f(r["top3_hi"]) * 100
            if poster:   # colour by family, hatch by model (readable in grayscale), no border around marks
                fill, ink, hatch = poster_style(r["method"])
                ax.barh(y, rate, color=fill, edgecolor=ink, hatch=hatch, linewidth=0, height=0.66)
                ax.errorbar(rate, y, xerr=[[rate - lo], [hi - rate]], fmt="none", ecolor=TEXT, elinewidth=2.5, capsize=7)
                c = f(r.get("median_cost_usd"))   # n is constant on the poster (in the heading): show the cost instead
                tag = "$0 per pair" if not c else (f"${c:.2f} per pair" if c >= 0.01 else f"${c:.3f} per pair")
            else:
                hatch, _, grey = style(r["method"])
                ax.barh(y, rate, color=grey, edgecolor="black", hatch=hatch, height=0.7)
                ax.errorbar(rate, y, xerr=[[rate - lo], [hi - rate]], fmt="none", ecolor="black", capsize=3)
                tag = f"n={r['top3_n']}"
            ax.text(min(hi + 2, 96), y, tag, va="center",
                    fontsize=plt.rcParams["ytick.labelsize"] if poster else plt.rcParams["font.size"] * 0.8, zorder=5,
                    bbox=dict(facecolor="white", edgecolor="none", pad=2) if poster else None)
        ax.set_yticks(list(ys))
        ax.set_yticklabels([label_of(r["method"], poster) for r in rows])
        ax.set_xlim(0, 100)
        if poster:
            from matplotlib.patches import Patch
            present = {r["method"].split(":")[0] for r in rows}
            handles = [Patch(facecolor=FP, label="Forkpoint (alignment)")]
            if any(r["method"] == "forkpoint:textdiff" for r in rows):
                handles.append(Patch(facecolor=FP, edgecolor="#ffffff", hatch="//", linewidth=0, label="Forkpoint (line diff)"))
            for fam, model in (("opus", "Claude Opus 5.5"), ("fable", "Claude Fable 5.2"), ("haiku", "Claude Haiku 5.5")):
                if fam in present:
                    fill, ink, hatch = poster_style(fam)
                    handles.append(Patch(facecolor=fill, edgecolor=ink, hatch=hatch, linewidth=0, label=model))
            if any(r["method"].startswith("forkpoint:") for r in rows):
                handles.append(Patch(facecolor=GREY, label="Forkpoint ablation"))
            if any(r["method"].startswith("trivial:") for r in rows):
                handles.append(Patch(facecolor=GREY_INK, label="Trivial guess, added after the results"))
            ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.0, 0.985), bbox_transform=fig.transFigure,
                      ncol=3 if len(handles) > 4 else len(handles), frameon=False,
                      handlelength=1.7, handleheight=1.3, columnspacing=1.2, borderaxespad=0.3,
                      fontsize=plt.rcParams["font.size"] * 0.85)
            ax.set_xlabel("Blind-labelled decisive step in the top 3 (% of held-out pairs, Wilson 95% intervals)")
            ax.xaxis.set_label_coords(0.36, -0.085)          # shifted left of centre, as laid out on the poster
            low = any(r["method"].startswith("trivial:") for r in rows)   # keep clear of the top bar's cost tag
            ax.text(0.99, 0.42 if low else 0.52, "Cost: median per pair, list price", rotation=90, transform=ax.transAxes,
                    ha="right", va="center", color=TEXT, fontsize=plt.rcParams["xtick.labelsize"])
            ax.grid(axis="x", color=GRID, linewidth=1)
            for side in ("top", "right"):
                ax.spines[side].set_visible(False)
            ax.tick_params(axis="y", length=0)
        else:
            ax.set_xlabel("Decisive step in the top 3 (% of held-out pairs, Wilson 95% interval, dotted line = the 70% target)")
            ax.axvline(70, color="black", linestyle=":", linewidth=1)
            ax.grid(axis="x", linewidth=0.4, alpha=0.6)
        ax.set_axisbelow(True)
        if poster:   # explicit margins: tight_layout would shrink the axes to fit the legend above them
            fig.subplots_adjust(left=0.25, right=0.985, top=0.92, bottom=0.1)
        save(fig, out, name)


def fig_file_top3(summary: list[dict], out: Path) -> None:
    """Poster: share of pairs whose transplant-verified causal file is in each method's top 3 (ground truth 2),
    same methods, colours and hatches as the headline chart."""
    name = "file_top3_poster"
    rows = [r for r in summary if r.get("headline") == "1" and f(r.get("file_top3_rate")) is not None
            and r["method"] not in ("forkpoint:rule-sum", "forkpoint:rule-earliest", "forkpoint:strict")
            and not r["method"].startswith("forkpoint:without-")]
    if not rows:
        return skip(name, "no headline rows with a file-level rate in summary.csv")
    rows.sort(key=lambda r: (f(r["file_top3_rate"]), r["method"]))
    with plt.rc_context(POSTER):
        fig, ax = plt.subplots(figsize=(16, 10.5))
        ys = range(len(rows))
        for y, r in zip(ys, rows):
            rate, lo, hi = f(r["file_top3_rate"]) * 100, f(r["file_top3_lo"]) * 100, f(r["file_top3_hi"]) * 100
            fill, ink, hatch = poster_style(r["method"])
            ax.barh(y, rate, color=fill, edgecolor=ink, hatch=hatch, linewidth=0, height=0.66)
            ax.errorbar(rate, y, xerr=[[rate - lo], [hi - rate]], fmt="none", ecolor=TEXT, elinewidth=2.5, capsize=7)
        ax.set_yticks(list(ys))
        ax.set_yticklabels([label_of(r["method"], True) for r in rows])
        ax.set_xlim(0, 100)
        ax.set_xlabel("Causal file in the top 3 (% of pairs with one causal file, Wilson 95% intervals)")
        ax.xaxis.set_label_coords(0.40, -0.11)
        ax.grid(axis="x", color=GRID, linewidth=1)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(axis="y", length=0)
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
            fill = poster_style(r["method"])[0] if poster else grey
            ax.errorbar(x, rate, yerr=[[rate - lo], [hi - rate]], fmt=marker, color=TEXT if poster else "black", mfc=fill,
                        mec="white" if poster else "black", ms=18 if poster else 8, capsize=6 if poster else 3,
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
        ax.set_ylabel("Time to answer (minutes, triangles reached the cap)")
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
        ax.set_xlim(0, 100)
        ax.grid(axis="x", linewidth=0.4, alpha=0.6)
        ax.set_axisbelow(True)
        handles, labels = ax.get_legend_handles_labels()
        uniq = dict(zip(labels, handles))
        ax.legend(uniq.values(), uniq.keys(), loc="lower right")
        save(fig, out, name)


# --------------------------------------------------------------------------- (f) development vs held-out (poster)

def fig_slope(dev: list[dict], ho: list[dict], table: list[dict], out: Path) -> None:
    """Top-3 rate on the development pairs (where the weights were fitted) and on the held-out pairs, one line
    per method; Forkpoint's leave-one-run-out CV rate on the development side as an open marker."""
    name = "dev_vs_heldout_poster"
    want = [("forkpoint", "Forkpoint"), ("forkpoint:textdiff", "Forkpoint (line diff)"),
            ("opus:B2", "Claude Opus 5.5 (both traces)")]

    def pick(rows, m):
        return next((r for r in rows if r["method"] == m and r.get("headline") == "1" and f(r.get("top3_rate")) is not None), None)

    pts = [(m, label, pick(dev, m), pick(ho, m)) for m, label in want]
    pts = [(m, label, d, h) for m, label, d, h in pts if d and h]
    if not pts:
        return skip(name, "no method with a headline top-3 rate in both summaries")
    cv = next((f(r.get("cv_top3_rate")) for r in table if r.get("variant") == "fitted" and r.get("unit") == "pair"), None)
    n_dev, n_ho = pts[0][2].get("n_pairs", "?"), pts[0][3].get("n_pairs", "?")
    from matplotlib.ticker import FuncFormatter
    with plt.rc_context(POSTER):
        fig, ax = plt.subplots(figsize=(10, 6.8))
        ends: dict[tuple[int, int], bool] = {}     # (side, rounded value): tied methods share one value label
        for m, label, d, h in pts:
            fill = poster_style(m)[0]
            marker = style(m)[1]
            y0, y1 = f(d["top3_rate"]) * 100, f(h["top3_rate"]) * 100
            ax.plot([0, 1], [y0, y1], color=fill, linewidth=5, marker=marker, markersize=17, mec="white", mew=2.5,
                    solid_capstyle="round", label=label, zorder=3 if m == "forkpoint" else 2)
            ends[(0, round(y0))] = ends[(1, round(y1))] = True
        for (side, y) in ends:
            ax.text(-0.05 if side == 0 else 1.05, y, f"{y:.0f}%", ha="right" if side == 0 else "left", va="center")
        ax.set_xlim(-0.6, 1.35)
        ax.set_ylim(0, 70)
        ax.set_xticks([0, 1])
        ax.set_xticklabels([f"development pairs\n(n = {n_dev})", f"held-out pairs\n(n = {n_ho})"])
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
        ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2, frameon=False, handlelength=2.0,
                  columnspacing=1.2, borderaxespad=0.3, fontsize=plt.rcParams["font.size"] * 0.85)
        ax.grid(axis="y", color=GRID, linewidth=1)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(axis="x", length=0)
        fig.subplots_adjust(left=0.11, right=0.97, top=0.8, bottom=0.17)
        save(fig, out, name)


# --------------------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--score-dir", default=str(REPO / "results" / "score" / "a4"))
    ap.add_argument("--fit-dir", default=str(REPO / "results" / "fit"))
    ap.add_argument("--out", default=str(REPO / "results" / "figures"))
    ap.add_argument("--dev-score-dir", default=None,
                    help="development score dir; with it, the development-vs-held-out slope figure is drawn")
    args = ap.parse_args(argv)
    score, fit_dir, out = Path(args.score_dir), Path(args.fit_dir), Path(args.out)
    summary, per_pair = read(score / "summary.csv"), read(score / "per_pair.csv")
    sessions, timing, table = read(score / "sessions_scored.csv"), read(score / "timing.csv"), read(fit_dir / "table.csv")
    fig_top3(summary, out)
    fig_top3(summary, out, poster=True)
    fig_file_top3(summary, out)
    fig_cost(summary, out)
    fig_cost(summary, out, poster=True)
    fig_tokens(per_pair, out)
    fig_time(sessions, timing, out)
    fig_ablation(table, out)
    if args.dev_score_dir:
        fig_slope(read(Path(args.dev_score_dir) / "summary.csv"), summary, table, out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
