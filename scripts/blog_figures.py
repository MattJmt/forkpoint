#!/usr/bin/env python3
"""Draw the blog post's pictures from the files in data/ and results/.

    .venv/bin/python scripts/blog_figures.py      # writes results/figures/blog/

In the post (the cover, then the four pictures of the poster):
  cover.webp           two runs drawn as a DNA helix that forks (illustration, not data, needs Chrome)
  how_it_works.webp    the "How it works" diagram, from poster/poster.template.html (schematic, needs Chrome)
  example_output.webp  the side-by-side view of results/examples/
  top3_by_method.svg   labelled step in the top 3, with cost per pair (results/score/a4/summary.csv), plus the
                       "last three steps" guess, added after the results (label_position.csv)
  file_top3.svg        causal file in the top 3 (results/score/a4/summary.csv)
Behind numbers in the text:
  top3_heldout.svg     the first chart with the "last three steps" guess added
  label_position.svg   how far before the end of the failing run the labelled step is, 24 pairs
  label_position.csv   the values behind it, and the share of failing steps the alignment matches
  pilot_times.svg      timing pilot, one mark per session (results/pilot/sessions.csv)
"""
from __future__ import annotations

import csv
import math
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import median

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))
import figures  # noqa: E402
from figures import CLAUDE, CLAUDE_INK, FP, FP_INK, GREY, GREY_INK, GRID, TEXT  # noqa: E402
from forkpoint.config import Config  # noqa: E402
from forkpoint.rank import diagnose_pair  # noqa: E402
from forkpoint.runs import find_pair  # noqa: E402
from forkpoint.stats import Proportion  # noqa: E402
from forkpoint.trace import read_trace  # noqa: E402

OUT = REPO / "results/figures/blog"
STYLE = {"font.size": 12, "axes.labelsize": 12, "xtick.labelsize": 11.5, "ytick.labelsize": 12, "legend.fontsize": 11.5,
         "font.family": "sans-serif", "font.sans-serif": ["Noto Sans", "DejaVu Sans"], "axes.edgecolor": "#8a8a8a",
         "axes.labelcolor": TEXT, "xtick.color": TEXT, "ytick.color": TEXT, "text.color": TEXT, "hatch.linewidth": 1.0,
         "axes.spines.top": False, "axes.spines.right": False, "svg.hashsalt": "forkpoint", "figure.facecolor": "white"}
METHODS = [("forkpoint", "Forkpoint (alignment)", FP, FP_INK, ""), ("forkpoint:textdiff", "Forkpoint (line diff)", FP, "white", "//"),
           ("opus:B1", "Opus 5.5, failing run only", CLAUDE, CLAUDE_INK, ""), ("opus:B2", "Opus 5.5, both runs", CLAUDE, CLAUDE_INK, ""),
           ("opus:B3", "Opus 5.5, Forkpoint's windows", CLAUDE, CLAUDE_INK, "//"), ("fable:B2", "Fable 5.2, both runs", CLAUDE, CLAUDE_INK, ""),
           ("fable:B3", "Fable 5.2, Forkpoint's windows", CLAUDE, CLAUDE_INK, "//"), ("haiku:B2", "Haiku 5.5, both runs", CLAUDE, CLAUDE_INK, ""),
           ("haiku:B3", "Haiku 5.5, Forkpoint's windows", CLAUDE, CLAUDE_INK, "//")]


def rows_of(path: str) -> list[dict]:
    p = REPO / path
    return list(csv.DictReader(open(p, newline=""))) if p.exists() else []


def save(fig, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / name, bbox_inches="tight", metadata={"Date": None})
    plt.close(fig)
    print("wrote", (OUT / name).relative_to(REPO))


def label_positions() -> list[dict]:
    labels = {r["fail_trace"]: r for r in rows_of("data/labels_heldout.csv")}
    main = [r["pair"] for r in rows_of("data/heldout_draw.csv") if r["role"] == "accuracy"]
    follow = list(dict.fromkeys(r["pair"] for r in rows_of("results/followup/per_pair.csv")))
    out, cfg = [], Config.load(REPO / "results/fit/config.json")
    for group, pairs in (("held-out", main), ("follow-up", follow)):
        for pid in pairs:
            p = find_pair(pid)
            lab, n = labels[p.failing.key], len(read_trace(p.failing.trace_path).steps)
            hit = any(int(lab["window_lo"]) <= s <= int(lab["window_hi"]) for s in (n, n - 1, n - 2))
            out.append({"set": group, "pair": pid, "steps_in_failing_run": n, "label_step": int(lab["step"]),
                        "steps_before_end": n - int(lab["step"]), "cause": lab["cause"], "last_three_steps_hit": int(hit),
                        "matched_share": round(1 - len(diagnose_pair(p, cfg).alignment.unmatched_failing()) / n, 3)})
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "label_position.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    return out


def fig_top3(pos: list[dict]) -> None:
    s = {r["method"]: r for r in rows_of("results/score/a4/summary.csv") if r.get("headline") == "1"}
    held = [r["last_three_steps_hit"] for r in pos if r["set"] == "held-out"]
    guess = Proportion(sum(held), len(held))
    bars = [(lab, float(s[m]["top3_rate"]), float(s[m]["top3_lo"]), float(s[m]["top3_hi"]), c, ink, h) for m, lab, c, ink, h in METHODS]
    bars.append(("Always the last three steps", guess.hits / guess.n, *guess.wilson(), GREY, GREY_INK, ""))
    fig, ax = plt.subplots(figsize=(8, 4.9))
    for i, (lab, r, lo, hi, c, ink, h) in enumerate(bars):
        y = -i - (0.35 if i > 1 else 0) - (0.35 if i == len(bars) - 1 else 0)
        ax.barh(y, r * 100, color=c, edgecolor=ink, hatch=h, linewidth=0, height=0.62)
        ax.errorbar(r * 100, y, xerr=[[(r - lo) * 100], [(hi - r) * 100]], fmt="none", ecolor=TEXT, elinewidth=1.3, capsize=3.5)
        ax.text(hi * 100 + 2, y, f"{r:.0%}", va="center")
        ax.text(-1.5, y, lab, va="center", ha="right")
    ax.set_yticks([])
    ax.set_xlim(0, 100)
    ax.set_xlabel(f"Pairs with the labelled step in the top 3 (%), {guess.n} held-out pairs")
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    save(fig, "top3_heldout.svg")


def fig_positions(pos: list[dict]) -> None:
    width, top = 5, 90
    edges = list(range(0, top, width))
    count = lambda rs: [sum(e <= r["steps_before_end"] < e + width for r in rs) for e in edges]
    budget = count([r for r in pos if r["cause"] == "budget exhausted"])
    other = count([r for r in pos if r["cause"] != "budget exhausted"])
    fig, ax = plt.subplots(figsize=(8, 3.5))
    x = [e + width / 2 for e in edges]
    ax.bar(x, budget, width=width - 0.7, color=FP_INK, label="ran out of budget")
    ax.bar(x, other, width=width - 0.7, bottom=budget, color="#9fd0d6", hatch="//", edgecolor="white", linewidth=0, label="any other cause")
    ax.text(width + 1.2, budget[0] + other[0] - 0.6, f"{budget[0] + other[0]} of {len(pos)} labels are in\nthe last five steps", va="top",
            bbox=dict(facecolor="white", edgecolor="none", pad=2))
    ax.set_xticks(range(0, top + 1, 10))
    ax.set_xlim(0, top)
    ax.set_xlabel("Steps between the labelled step and the end of the failing run")
    ax.set_ylabel("Failing runs")
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.legend(loc="upper right", title="Labelled cause", alignment="left", facecolor="white", edgecolor="none", framealpha=1)
    save(fig, "label_position.svg")


def fig_pilot() -> None:
    rows = rows_of("results/pilot/sessions.csv")
    if not rows:
        return print("skipped pilot_times.svg: no results/pilot/sessions.csv yet")
    fig, ax = plt.subplots(figsize=(8, 2.7))
    spec = [("manual", "By hand", GREY_INK, "o"), ("opus", "With Opus 5.5's answer", CLAUDE, "s"), ("forkpoint", "With Forkpoint", FP, "D")]
    for i, (cond, lab, colour, marker) in enumerate(spec):
        m = [float(r["minutes_censored"]) * 60 if r["capped"] == "1" else float(r["seconds"]) for r in rows if r["condition"] == cond]
        if m:
            m.sort()                                   # marks closer than 4 s are moved apart vertically
            dy = [-0.13 if k + 1 < len(m) and m[k + 1] - v < 4 else 0.13 if k and v - m[k - 1] < 4 else 0 for k, v in enumerate(m)]
            ax.scatter(m, [-i + d for d in dy], s=70, color=colour, marker=marker, edgecolor="white", linewidth=1.2, zorder=3)
            ax.plot([median(m)] * 2, [-i - 0.28, -i + 0.28], color=TEXT, linewidth=2, zorder=2)
            ax.text(median(m), -i + 0.33, f"median {median(m):.0f} s", ha="center", va="bottom", fontsize=11)
    ax.set_yticks([0, -1, -2], [s[1] for s in spec])
    ax.set_ylim(-2.6, 0.8)
    ax.set_xlim(0, max(float(r["seconds"]) for r in rows) * 1.05)
    ax.set_xlabel("Time to an answer (seconds)")
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    save(fig, "pilot_times.svg")


def poster_plots(pos: list[dict]) -> None:
    """The two result charts of the poster, as SVG: same data, same drawing code. The step chart also
    shows the "last three steps" guess (post hoc), so that the chart and the text tell the same story."""
    def save_svg(fig, out, name):
        fig.savefig(OUT / f"{name.replace('_poster', '')}.svg", bbox_inches="tight", metadata={"Date": None})
        plt.close(fig)
        print(f"wrote results/figures/blog/{name.replace('_poster', '')}.svg")
    original, figures.save = figures.save, save_svg
    summary = rows_of("results/score/a4/summary.csv")
    held = [r["last_three_steps_hit"] for r in pos if r["set"] == "held-out"]
    guess = Proportion(sum(held), len(held))
    lo, hi = guess.wilson()
    trivial = {"method": "trivial:last3", "headline": "1", "top3_rate": guess.hits / guess.n, "top3_lo": lo, "top3_hi": hi,
               "top3_n": guess.n, "median_cost_usd": 0}
    try:
        with plt.rc_context({"svg.hashsalt": "forkpoint"}):
            figures.fig_top3(summary + [trivial], OUT, poster=True)
            figures.fig_file_top3(summary, OUT)
    finally:
        figures.save = original


def screenshot(body: str, name: str, box: tuple[int, int, int, int] = (0, 0, 1600, 900)) -> None:
    """Render a 1600 x 900 page with headless Chrome and save the part inside box as WebP."""
    chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
    if not chrome:
        return print(f"skipped {name}: needs headless Chrome")
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "page.html").write_text('<!doctype html><meta charset="utf-8">' + body)
        subprocess.run([chrome, "--headless", "--disable-gpu", "--hide-scrollbars", "--window-size=1600,1100",
                        f"--screenshot={d}/page.png", f"file://{d}/page.html"], check=True, capture_output=True)
        Image.open(f"{d}/page.png").convert("RGB").crop(box).save(OUT / name, quality=88, method=6)
    print(f"wrote results/figures/blog/{name}")


# The cover: four kinds of action stand in for the four bases.
BASES = {"A": ("#8CC7E8", "explore"), "C": ("#F3B33D", "edit"), "G": ("#B79AD9", "build"), "T": ("#7CC48D", "test")}
SEQ_PASS, SEQ_FAIL = "AACGTCT", "AAC-TAA"        # an optimal alignment under Forkpoint's scores (4 matches, 1 gap, 2 mismatches)
PASS_INK, FAIL_INK = FP, "#B8433A"


def cover() -> None:
    """cover.webp, 1600 x 900: the two runs as the strands of a DNA helix that forks (illustration, not data)."""
    axis, amp, half_turn, x0, fork, end = 292, 104, 212, 68, 916, 1290
    wave = lambda x: math.cos(math.pi * (x - fork) / half_turn)           # 1 at the fork: passing strand on top, flat tangent
    depth = lambda x: math.sin(math.pi * (x - fork) / half_turn)          # sign says which strand is in front

    def spread(x):                                                        # distance of a strand from the axis after the fork
        t = min(1.0, (x - fork) / 300)
        return amp + 62 * t * t * (3 - 2 * t)

    y_pass = lambda x: axis - (amp * wave(x) if x <= fork else spread(x))
    y_fail = lambda x: axis + (amp * wave(x) if x <= fork else spread(x))
    line = lambda f, a, b: "M" + " L".join(f"{x:.1f},{f(x):.1f}" for x in [a + (b - a) * i / 60 for i in range(61)])
    strand = lambda f, a, b, c: f'<path d="{line(f, a, b)}" stroke="{c}" stroke-width="15" fill="none" stroke-linecap="round"/>'
    halo = lambda f, x: f'<path d="{line(f, x - 21, x + 21)}" stroke="#fff" stroke-width="29" fill="none"/>'
    back, rungs, front = [], [], []
    for k in range(round((fork - x0) / half_turn)):                       # half turns, crest to crest, with one crossing in the middle
        a, b = fork - half_turn * (k + 1), fork - half_turn * k
        runs = [(y_pass, PASS_INK), (y_fail, FAIL_INK)]
        (ahead, c1), (behind, c2) = runs if depth((a + b) / 2) > 0 else runs[::-1]
        back.append(strand(behind, a, b, c2))
        front.append(halo(ahead, (a + b) / 2) + strand(ahead, a, b, c1))
    bar = lambda x, a, b, c: f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{a:.1f}" y2="{b:.1f}" stroke="{c}" stroke-width="15"/>'
    step, shared = 30.3, "AAACAGCATAACGTACAAGCTAACAGCT"
    for i, base in enumerate(shared):                                     # matched actions: one colour across both strands
        x = fork - 4 - step * i
        if x > x0 and abs(wave(x)) > 0.35:
            rungs.append(bar(x, y_pass(x), y_fail(x), BASES[base][0]))
    for i, (p, f) in enumerate(zip("CGTACGTCGTT", "AAGAACAAGAA")):           # after the fork each strand has its own actions
        x = fork + 44 + 31.5 * i
        rungs += [bar(x, y_pass(x), y_pass(x) + 62, BASES[p][0]), bar(x, y_fail(x), y_fail(x) - 62, BASES[f][0])]
    tails = strand(y_pass, fork, end, PASS_INK) + strand(y_fail, fork, end, FAIL_INK)
    text = lambda x, y, t, size=30, fill=TEXT, weight=400, anchor="start": (
        f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{weight}" text-anchor="{anchor}">{t}</text>')
    top, low = y_pass(end), y_fail(end)
    labels = (text(end + 30, top + 2, "passing run", 36, "#08707E", 700) + text(end + 30, top + 40, "tests pass ✓", 29, "#4a4a4a")
              + text(end + 30, low + 2, "failing run", 36, FAIL_INK, 700) + text(end + 30, low + 40, "tests fail ✗", 29, "#4a4a4a")
              + text(fork + 76, axis + 13, "the fork point", 38, TEXT, 700)
              + f'<circle cx="{fork + 40}" cy="{axis}" r="15" fill="#fff" stroke="{TEXT}" stroke-width="7"/>')

    def panel(x, w, gap, title, show, size):
        out, y1, y2, h = [text(x, 596, title, 31, TEXT, 700)], 624, 748, 70
        for i, (p, f) in enumerate(zip(SEQ_PASS, SEQ_FAIL)):
            left = x + i * (w + gap)
            for base, y in ((p, y1), (f, y2)):
                if base == "-":
                    out.append(f'<rect x="{left + 2}" y="{y + 2}" width="{w - 4}" height="{h - 4}" rx="9" fill="none" stroke="#8a8a8a" '
                               f'stroke-width="3" stroke-dasharray="9 7"/>' + text(left + w / 2, y + h / 2 + 10, "gap", 24, "#5f5f5f", 400, "middle"))
                else:
                    out.append(f'<rect x="{left}" y="{y}" width="{w}" height="{h}" rx="9" fill="{BASES[base][0]}"/>'
                               + text(left + w / 2, y + h / 2 + size * 0.36, show(base), size, TEXT, 700, "middle"))
            if p == f:
                out.append(f'<line x1="{left + w / 2}" x2="{left + w / 2}" y1="{y1 + h + 9}" y2="{y2 - 9}" stroke="{TEXT}" stroke-width="5"/>')
        return "".join(out)

    bottom = (panel(60, 58, 6, "Two DNA sequences", lambda b: b, 36)
              + panel(676, 117, 7, "Two agent runs", lambda b: BASES[b][1], 26)
              + text(662, 668, "passing", 24, "#08707E", 700, "end") + text(662, 792, "failing", 24, FAIL_INK, 700, "end"))
    screenshot(f"""<style>html,body{{margin:0;background:#fff}}</style><svg xmlns="http://www.w3.org/2000/svg" width="1600" height="900"
      viewBox="0 0 1600 900" font-family="Noto Sans, DejaVu Sans, sans-serif">{"".join(rungs)}{"".join(back)}{"".join(front)}{tails}{labels}{bottom}</svg>""",
               "cover.webp")


def how_it_works() -> None:
    """how_it_works.webp: the poster's "How it works" diagram (schematic, not data)."""
    page = (REPO / "poster/poster.template.html").read_text()
    flow = re.search(r'<svg[^>]*viewBox="0 0 1000[^"]*"[^>]*>(?:(?!</svg>).)*top 3 steps.*?</svg>', page, re.S).group(0)
    runs = re.search(r'<svg class="diagram" viewBox="0 0 1100 570".*?</svg>', page, re.S).group(0)
    runs = runs.replace('fill="url(#hatch)"', 'fill="#D3EAED"')         # plain fill: the text stays readable at blog width
    flow = flow.replace('font-size="23" text-anchor="middle" fill="#fff">each', 'font-size="21" text-anchor="middle" fill="#fff">each')
    screenshot(f"""<style>html,body{{margin:0;background:#fff}}
      body{{width:1600px;height:900px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:26px;
      font-family:"Noto Sans","DejaVu Sans",sans-serif}} svg{{display:block;width:1130px;height:auto;fill:#191919}}</style>{flow}{runs}""",
               "how_it_works.webp", (200, 36, 1400, 864))


def example_output() -> None:
    """example_output.webp: the side-by-side strip of the poster, with its two column titles."""
    strip = Image.open(next((REPO / "results/examples").glob("*.view.png"))).convert("RGB")
    head, font = 74, ImageFont.truetype(font_manager.findfont(font_manager.FontProperties(family="Noto Sans", weight="bold")), 36)
    im = Image.new("RGB", (strip.width, strip.height + head), "white")
    im.paste(strip, (0, head))
    draw = ImageDraw.Draw(im)
    draw.text((24, 12), "Passing run", font=font, fill=FP_INK)
    draw.text((strip.width // 2 + 24, 12), "Failing run", font=font, fill=FP_INK)
    im.save(OUT / "example_output.webp", quality=88, method=6)
    print("wrote results/figures/blog/example_output.webp")


if __name__ == "__main__":
    with plt.rc_context(STYLE):
        positions = label_positions()
        fig_top3(positions)
        fig_positions(positions)
        fig_pilot()
    poster_plots(positions)
    cover()
    how_it_works()
    example_output()
