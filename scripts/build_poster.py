#!/usr/bin/env python3
"""Build the poster from the result files: fill poster/poster.template.html, render PDF and preview.

    .venv/bin/python scripts/build_poster.py [--no-pdf] [--no-figures]

Reads   results/score/a3/{summary.csv,timing.csv}, results/fit/{table.csv,config.json}, results/fit/sweep/summary.csv,
        results/score/a4/{summary.csv,timing.csv,meta.json} (optional: PENDING markers when absent),
        data/labels.csv (number of labelled development runs), data/runs/ traces (step counts, via the package),
        results/baseline/<pair>/prompts/ is NOT read (prompt sizes come from results/score/a4/per_pair.csv).
Writes  results/figures/a3/, results/figures/a4/ (via scripts/figures.py), poster/poster.html (figures embedded
        as data URIs), poster/poster.pdf (36 x 24 in landscape, headless Chrome), poster/poster_preview.png.

No result number is typed by hand: every {{placeholder}} is filled from a file or shows a visible PENDING marker.
"""
from __future__ import annotations

import argparse
import base64
import csv
import datetime as dt
import json
import re
import shutil
import subprocess
from html import escape
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
POSTER = REPO / "poster"
TEMPLATE = POSTER / "poster.template.html"
FIGS = REPO / "results" / "figures"
PENDING = '<span class="mark">PENDING</span>'
MODELS = ("opus", "fable", "haiku")


def is_model_row(r: dict) -> bool:
    """Model rows carry the model short name in `family` (as scripts/figures.py expects) or family='model'."""
    return r.get("family") in MODELS or r.get("family") == "model"


PAGE_IN = (36, 24)   # poster page size in inches (width, height); must match @page in the template
PY = REPO / ".venv" / "bin" / "python"
PY = PY if PY.exists() else Path(sys.executable)


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def pct(x) -> str:
    try:
        return f"{100 * float(x):.0f}%"
    except (TypeError, ValueError):
        return PENDING


def sh(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def git(*args: str) -> str:
    r = sh(["git", "-C", str(REPO), *args])
    return r.stdout.strip() if r.returncode == 0 else ""


def img_tag(path: Path, alt: str) -> str:
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f'<img src="data:image/png;base64,{data}" alt="{alt}">'


def figure_or_pending(path: Path, alt: str, note: str) -> str:
    if path.exists():
        return img_tag(path, alt)
    return f'<div class="pending">{alt}<br>{note}</div>'


def chrome() -> str | None:
    for b in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if shutil.which(b):
            return b
    return None


# --------------------------------------------------------------------------- values

def dev_values(v: dict) -> None:
    summ = {r["method"]: r for r in read_csv(REPO / "results/score/a3/summary.csv") if r.get("role") == "accuracy"}
    fit = {r["variant"]: r for r in read_csv(REPO / "results/fit/table.csv") if r.get("unit") == "pair"}
    sweep = read_csv(REPO / "results/fit/sweep/summary.csv")
    timing = {r["condition"]: r for r in read_csv(REPO / "results/score/a3/timing.csv")}

    def m(method, col):
        return pct(summ.get(method, {}).get(col))

    fp = summ.get("forkpoint", {})
    v["dev_n_pairs"] = fp.get("n_pairs", PENDING)
    for key, method in (("dev", "forkpoint"), ("dev_priors", "forkpoint:priors"),
                        ("dev_textdiff", "forkpoint:textdiff"), ("dev_nophase", "forkpoint:without-phase")):
        v[f"{key}_top1"] = m(method, "top1_rate")
        v[f"{key}_top3"] = m(method, "top3_rate")
        v[f"{key}_file_top3"] = m(method, "file_top3_rate")
    fitted = fit.get("fitted", {})
    v["dev_cv_top3"] = pct(fitted.get("cv_top3_rate"))
    v["dev_cv_top1"] = pct(fitted.get("cv_top1_rate"))
    v["fit_moves"] = fitted.get("changes_from_priors", PENDING)
    unl = [r for r in sweep if r.get("unit") == "pair" and r.get("max_moves") in ("unlimited", "inf", "")]
    if not unl:   # tolerate other spellings of the column
        unl = [r for r in sweep if r.get("unit") == "pair" and str(r.get("max_moves", "")).lower().startswith(("unl", "inf", "none"))]
    v["dev_unlimited_top3"] = pct(unl[0].get("top3_rate") or unl[0].get("in_top3_rate")) if unl else PENDING
    v["dev_unlimited_cv_top3"] = pct(unl[0].get("cv_top3_rate")) if unl else PENDING
    runs = {r["fail_trace"] for r in read_csv(REPO / "data/labels.csv") if r.get("fail_trace")}
    v["dev_n_runs"] = str(len(runs)) if runs else PENDING
    man = timing.get("manual", {})
    v["manual_n"] = man.get("n", PENDING)
    v["manual_capped"] = man.get("n_capped", PENDING)
    v["manual_median_min"] = f"{float(man['median_minutes']):.1f}" if man.get("median_minutes") else PENDING


def condense_ratio(v: dict) -> None:
    """Median B2/B3 input-token ratio from per-pair model rows, if any exist (a4 first, then a3)."""
    for suite in ("a4", "a3"):
        rows = read_csv(REPO / f"results/score/{suite}/per_pair.csv")
        by = {}
        for r in rows:
            if not is_model_row(r) or not r.get("input_tokens"):
                continue
            fam = r.get("family") if r.get("family") in MODELS else r.get("model")
            by.setdefault((r.get("pair"), fam), {})[r.get("condition")] = float(r["input_tokens"])
        ratios = [d["B2"] / d["B3"] for d in by.values() if d.get("B2") and d.get("B3")]
        if ratios:
            ratios.sort()
            v["condense_ratio"] = f"{ratios[len(ratios) // 2]:.0f}&times;"
            return
    v["condense_ratio"] = PENDING


def heldout_values(v: dict) -> None:
    summ = [r for r in read_csv(REPO / "results/score/a4/summary.csv") if r.get("role") == "accuracy"]
    draw = read_csv(REPO / "data/heldout_draw.csv")
    v["heldout_n_tasks"] = str(len({r["task"] for r in draw if r.get("role") == "accuracy"})) if draw else PENDING
    fp = next((r for r in summ if r["method"] == "forkpoint"), None)
    v["heldout_n_pairs"] = fp["n_pairs"] if fp else PENDING
    headline_png = FIGS / "a4" / "top3_by_method_poster.png"
    cost_png = FIGS / "a4" / "accuracy_vs_cost_poster.png"
    if not cost_png.exists():
        cost_png = FIGS / "a4" / "accuracy_vs_cost.png"   # older figure set without the poster variant
    v["fig_headline"] = figure_or_pending(headline_png, "Held-out top-3 accuracy by method",
                                          "PENDING: results/score/a4 not built yet")
    v["fig_cost"] = figure_or_pending(cost_png, "Accuracy vs cost per diagnosis", "PENDING: held-out results")
    v["fig_slope"] = figure_or_pending(FIGS / "a4" / "dev_vs_heldout_poster.png", "Development vs held-out top-3",
                                       "PENDING: needs both score suites")
    v["heldout_fig_note"] = "" if headline_png.exists() else "(figure pending)"
    meta = json.loads((REPO / "results/score/a4/meta.json").read_text()) if (REPO / "results/score/a4/meta.json").exists() else {}
    v["cap_min"] = f"{float(meta['cap_s']) / 60:.0f}" if meta.get("cap_s") else PENDING
    cfg_path = REPO / "results/fit/config.json"
    cfg = json.loads(cfg_path.read_text()) if cfg_path.exists() else {}
    v["cfg_k"] = str(cfg.get("k", PENDING))
    v["n_weights"] = str(len(cfg["weights"])) if cfg.get("weights") else PENDING
    v["n_signals"] = str(len(cfg["signals"])) if cfg.get("signals") else PENDING
    halves = sorted((int(r["window_hi"]) - int(r["window_lo"])) / 2 for p in ("data/labels.csv", "data/labels_heldout.csv")
                    for r in read_csv(REPO / p) if r.get("window_hi") and r.get("window_lo"))
    v["label_halfwin"] = f"{halves[-1]:.0f}" if halves else PENDING   # the protocol window: step +/- this many
    if not summ:
        v["heldout_table"] = v["heldout_table_compact"] = \
            f'<p class="big">{PENDING}: held-out scoring runs after the blind labels are saved.</p>'
        v["claim_verdict"] = PENDING
        v["samples_note"] = f"Model samples per cell: {PENDING}."
        v["ho_best_small"] = PENDING
        return
    want = [("forkpoint", "Forkpoint (frozen)"),
            ("model:opus:B1", "Opus 5.5, failing trace only"), ("model:opus:B2", "Opus 5.5, both traces"),
            ("model:opus:B3", "Opus 5.5, Forkpoint-condensed"), ("model:fable:B2", "Fable 5.2, both traces"),
            ("model:fable:B3", "Fable 5.2, condensed"), ("model:haiku:B2", "Haiku 5.5, both traces"),
            ("model:haiku:B3", "Haiku 5.5, condensed")]
    by = {}
    for r in summ:
        fam = r.get("family") if r.get("family") in MODELS else r.get("model")
        key = f"model:{fam}:{r.get('condition')}" if is_model_row(r) else r["method"]
        if r.get("headline") in ("1", "True", "true", ""):
            by.setdefault(key, r)
    rows = ['<table><tr><th>Method</th><th class="n">top-1</th><th class="n">top-3</th><th class="n">95% CI</th>'
            '<th class="n">causal file in top 3</th><th class="n">median $/pair</th></tr>']
    for key, label in want:
        r = by.get(key)
        if not r:
            rows.append(f'<tr><td>{label}</td><td class="n" colspan="5">{PENDING}</td></tr>')
            continue
        ci = f"{pct(r['top3_lo'])}&ndash;{pct(r['top3_hi'])}"
        cost = f"{float(r['median_cost_usd']):.2f}" if r.get("median_cost_usd") not in (None, "") else PENDING
        ftop3 = pct(r["file_top3_rate"]) if r.get("file_top3_rate") not in (None, "") else "&ndash;"
        cls = ' class="hl"' if key == "forkpoint" else ""
        rows.append(f'<tr{cls}><td>{label}</td><td class="n">{pct(r["top1_rate"])}</td><td class="n">{pct(r["top3_rate"])}</td>'
                    f'<td class="n">{ci}</td><td class="n">{ftop3}</td><td class="n">{cost}</td></tr>')
    rows.append("</table>")
    v["heldout_table"] = "\n".join(rows)
    # compact poster table: Forkpoint, Opus with both traces, the plain text diff, and the best Fable/Haiku cell
    # (highest top-3, then top-1, then lowest median cost); the row class carries the colour theme
    small = [(k, by[k]) for k in ("model:fable:B2", "model:fable:B3", "model:haiku:B2", "model:haiku:B3") if k in by]
    best = max(small, key=lambda kv: (float(kv[1]["top3_rate"]), float(kv[1]["top1_rate"]),
                                      -float(kv[1].get("median_cost_usd") or 0))) if small else None
    names, conds = {"fable": "Fable 5.2", "haiku": "Haiku 5.5"}, {"B2": "both traces", "B3": "condensed windows"}
    compact = [("forkpoint", "Forkpoint (alignment)", "fp"), ("forkpoint:textdiff", "Forkpoint (line diff)", "fp2"),
               ("model:opus:B2", "Claude Opus 5.5, both traces", "claude")]
    if best:
        _, fam, cond = best[0].split(":")
        v["ho_best_small"] = f"{names[fam]}, {conds[cond]}"
        compact.append((best[0], f"Claude {names[fam]}, {conds[cond]}", "claude"))
    else:
        v["ho_best_small"] = PENDING
    rows = ['<table class="compact"><tr><th>Method</th><th class="n">top-1</th><th class="n">top-3 (95% CI)</th>'
            '<th class="n">causal file in top 3</th><th class="n">$ per pair</th></tr>']
    for key, label, cls in compact:
        r = by.get(key)
        if not r:
            rows.append(f'<tr class="row-{cls}"><td>{label}</td><td class="n" colspan="4">{PENDING}</td></tr>')
            continue
        cost = f"{float(r['median_cost_usd']):.2f}" if r.get("median_cost_usd") not in (None, "") else PENDING
        ftop3 = pct(r["file_top3_rate"]) if r.get("file_top3_rate") not in (None, "") else "&ndash;"
        rows.append(f'<tr class="row-{cls}"><td>{label}</td><td class="n">{pct(r["top1_rate"])}</td>'
                    f'<td class="n">{pct(r["top3_rate"])} <span class="ci">({pct(r["top3_lo"])}&ndash;{pct(r["top3_hi"])})</span></td>'
                    f'<td class="n">{ftop3}</td><td class="n">{cost}</td></tr>')
    rows.append("</table>")
    v["heldout_table_compact"] = "\n".join(rows)
    fpr, opus = by.get("forkpoint"), by.get("model:opus:B2")
    if fpr and opus:
        f3, o3 = float(fpr["top3_rate"]), float(opus["top3_rate"])
        met = f3 >= 0.70 and (f3 - o3) >= 0.15
        v["claim_verdict"] = (f"{'met' if met else 'not met'}: Forkpoint {pct(f3)} vs Opus (both traces) {pct(o3)} top-3 "
                              f"(n = {fpr['n_pairs']}).")
    else:
        v["claim_verdict"] = PENDING
    n_rows = [int(r.get("n_rows") or 0) for r in summ if is_model_row(r)]
    n_pairs = [int(r.get("n_pairs") or 0) for r in summ if is_model_row(r)]
    if n_rows and n_pairs and max(n_pairs):
        per = max(n_rows) / max(n_pairs)
        if abs(per - 3) < 0.01:
            v["samples_note"] = ("3 model samples per cell, as planned (sample 1 is primary; majority and "
                                 "any-of-3 rows are in results/score/a4/).")
        else:
            v["samples_note"] = (f"Model samples per cell: about {per:.0f} (the protocol planned 3); "
                                 "model variance is therefore mostly unmeasured.")
    else:
        v["samples_note"] = f"Model samples per cell: {PENDING}."
    # held-out sentences for the "what we learned" column (every value from summary.csv)
    def rate(key, col):
        r = by.get(key)
        return pct(r[col]) if r and r.get(col) not in (None, "") else PENDING
    v["ho_fp_top3"] = rate("forkpoint", "top3_rate")
    v["ho_haiku_b3_top3"] = rate("model:haiku:B3", "top3_rate")
    v["ho_fp_file3"] = rate("forkpoint", "file_top3_rate")
    v["ho_textdiff_file3"] = rate("forkpoint:textdiff", "file_top3_rate")
    v["ho_opus_b2_file3"] = rate("model:opus:B2", "file_top3_rate")
    def cost(key):
        r = by.get(key)
        return float(r["median_cost_usd"]) if r and r.get("median_cost_usd") not in (None, "") else None
    c_h, c_o = cost("model:haiku:B3"), cost("model:opus:B2")
    v["ho_haiku_b3_cost"] = (f"{c_h:.3f}" if c_h < 0.01 else f"{c_h:.2f}") if c_h is not None else PENDING
    v["ho_opus_b2_cost"] = f"{c_o:.2f}" if c_o is not None else PENDING
    v["ho_cost_ratio"] = f"{round(c_o / c_h, -1):.0f}" if c_h and c_o else PENDING
    v["fig_file"] = figure_or_pending(FIGS / "a4" / "file_top3_poster.png", "Causal file in the top 3, by method",
                                      "PENDING: file-level figure")
    v["ho_textdiff_top3"] = rate("forkpoint:textdiff", "top3_rate")
    v["ho_opus_b2_top3"] = rate("model:opus:B2", "top3_rate")
    files = [(float(r["file_top3_rate"]), r.get("file_top3_n")) for r in by.values()
             if r.get("file_top3_rate") not in (None, "") and not r["method"].startswith("forkpoint:")]
    if files:
        v["ho_file_min"], v["ho_file_max"] = pct(min(x for x, _ in files)), pct(max(x for x, _ in files))
        v["ho_file_n"] = files[0][1] or PENDING
    else:
        v["ho_file_min"] = v["ho_file_max"] = v["ho_file_n"] = PENDING


def pooled_values(v: dict) -> None:
    """Where the labels fall, over every labelled fresh pair (main held-out draw + follow-up draw): how many
    sit in the failing run's last five steps, and what the trivial 'last three steps' answer would score."""
    v["pool_n"] = v["pool_tail_n"] = v["pool_trivial_top3"] = PENDING
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    try:
        from forkpoint.runs import find_pair
        from forkpoint.trace import read_trace
    except ImportError as e:
        print(f"pooled_values: {e}"); return
    labels = {r["fail_trace"]: r for r in read_csv(REPO / "data/labels_heldout.csv")}
    pairs = [r["pair"] for r in read_csv(REPO / "data/heldout_draw.csv") if r.get("role") == "accuracy"]
    pairs += [r["pair"] for r in read_csv(REPO / "data/followup_draw.csv") if not r.get("excluded")]
    n = tail = trivial = 0
    for pid in pairs:
        try:
            pr = find_pair(pid)
        except Exception as e:
            print(f"pooled_values: {pid}: {e}"); continue
        lab = labels.get(pr.failing.key)
        if not lab:
            continue
        nf = len(read_trace(pr.failing.trace_path).steps); lo, hi = int(lab["window_lo"]), int(lab["window_hi"])
        n += 1; tail += int(nf - int(lab["step"]) <= 4); trivial += int(any(lo <= s <= hi for s in (nf, nf - 1, nf - 2)))
    if n:
        v["pool_n"], v["pool_tail_n"], v["pool_trivial_top3"] = str(n), str(tail), pct(trivial / n)


def pilot_line(v: dict) -> None:
    """Held-out manual sessions on accuracy pairs are the labelling sessions themselves (their answer is
    the label, so no accuracy is reported for them); sessions on pilot pairs are the timing pilot."""
    roles = {r["pair"]: r.get("role") for r in read_csv(REPO / "data/heldout_draw.csv")}
    rows = read_csv(REPO / "results/score/a4/sessions_scored.csv")
    cap_min = 10.0

    def summary(rs):
        mins = sorted(min(float(r["seconds"]) / 60, cap_min) for r in rs)
        capped = sum(1 for r in rs if r.get("capped") in ("1", "True", "true"))
        med = mins[len(mins) // 2] if len(mins) % 2 else (mins[len(mins) // 2 - 1] + mins[len(mins) // 2]) / 2
        med_s = f"{med:.1f}&nbsp;min" if capped <= len(rs) / 2 else f"&gt; {cap_min:.0f}&nbsp;min"
        return med_s, capped

    lab = [r for r in rows if roles.get(r["pair"]) == "accuracy" and r.get("condition") == "manual"]
    v["ho_manual_n"], v["ho_manual_capped"], v["ho_manual_median_min"] = PENDING, PENDING, PENDING
    if lab:
        med_s, capped = summary(lab)
        v["ho_manual_n"], v["ho_manual_capped"], v["ho_manual_median_min"] = str(len(lab)), str(capped), med_s
        v["heldout_manual_line"] = (f"<b>Held-out labelling sessions</b> (by hand, before any tool or model output): "
                                    f"median {med_s} per diagnosis, {capped} of {len(lab)} hit the 10-minute cap "
                                    f"(time censored there).")
    else:
        v["heldout_manual_line"] = f"<b>Held-out labelling sessions:</b> {PENDING}."
    parts = []
    for cond, label in (("manual", "by hand"), ("opus", "with Opus's answer"), ("forkpoint", "with Forkpoint")):
        rs = [r for r in rows if roles.get(r["pair"]) == "pilot" and r.get("condition") == cond]
        if rs:
            med_s, capped = summary(rs)
            parts.append(f"{label} median {med_s} (n = {len(rs)}, {capped} capped)")
    v["pilot_line"] = ("; ".join(parts) + " (one participant; reported as a pilot).") if parts else \
        "not run (one participant; would be reported as a pilot)."


def example_answer(v: dict) -> None:
    """A real Forkpoint answer for the poster: the first held-out accuracy pair, in draw order, whose
    blind label is in Forkpoint's top 3 (rule fixed here; output saved under results/examples/)."""
    draw = [r for r in read_csv(REPO / "data/heldout_draw.csv") if r.get("role") == "accuracy"]
    per = {r["pair"]: r for r in read_csv(REPO / "results/score/a4/per_pair.csv") if r.get("method") == "forkpoint"}
    pair = next((d["pair"] for d in draw if per.get(d["pair"], {}).get("top3_hit") == "1"), None)
    if not pair:
        v["example_pair"] = v["example_diff"] = v["example_caption"] = PENDING
        return
    out_dir = REPO / "results" / "examples"; out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{pair}.diff.txt"
    r = sh([sys.executable, "-m", "forkpoint", "diff", pair, "--config", str(REPO / "results/fit/config.json")], cwd=REPO)
    if r.returncode != 0:
        v["example_pair"], v["example_diff"], v["example_caption"] = pair, PENDING, r.stderr.strip()[:200]
        return
    out.write_text(r.stdout)
    lab = per[pair]
    v["example_pair"] = pair
    lines = [l for l in r.stdout.rstrip().splitlines()[1:]          # the pair id is in the heading
             if l.strip() and not l.startswith("Top 3 steps")]       # blank lines and the column header
    v["example_diff"] = escape("\n".join(lines))
    v["example_caption"] = (f"Blind label: step {lab['label_step']} ({lab['label_cause']}), window "
                            f"{lab['label_lo']}&ndash;{lab['label_hi']}. The labelled step is Forkpoint's rank "
                            f"{lab['label_rank'] or '&ndash;'}.")


def trace_values(v: dict) -> None:
    """Shortest and longest trace behind the scored pairs of both suites, read from data/runs via the package."""
    v["steps_min"] = v["steps_max"] = PENDING
    try:
        sys.path.insert(0, str(REPO))
        from forkpoint.runs import all_pairs
        from forkpoint.trace import read_trace
        ns = []
        for suite in ("a3", "a4"):
            ids = {r["pair"] for r in read_csv(REPO / f"results/score/{suite}/per_pair.csv") if r.get("method") == "forkpoint"}
            for p in all_pairs(suite):
                if p.id in ids:
                    ns += [len(read_trace(p.passing.trace_path).steps), len(read_trace(p.failing.trace_path).steps)]
        if ns:
            v["steps_min"], v["steps_max"] = str(min(ns)), str(max(ns))
    except Exception as e:   # the poster then shows the PENDING marker
        print(f"trace lengths: {e}")


def example_view(v: dict) -> None:
    """A rendered strip of Forkpoint's side-by-side HTML view for the poster pair, centred on its
    top-ranked step: the real `forkpoint diff --html` page, with the header hidden and the table
    widths fixed, screenshotted by headless Chrome and cropped. Saved under results/examples/."""
    import re, tempfile
    pair_id = v.get("example_pair")
    v["example_view"] = v["example_pass_run"] = v["example_fail_run"] = PENDING
    if not pair_id or pair_id == PENDING or chrome() is None:
        return
    try:
        from PIL import Image
        from forkpoint.runs import find_pair
    except ImportError as e:
        print(f"example_view: {e}"); return
    pair = find_pair(pair_id)
    v["example_pass_run"], v["example_fail_run"] = escape(pair.passing.run), escape(pair.failing.run)
    out_dir = REPO / "results" / "examples"; out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / f"{pair_id}.html"
    r = sh([sys.executable, "-m", "forkpoint", "diff", pair_id, "--config", str(REPO / "results/fit/config.json"),
            "--html", str(html_path)], cwd=REPO)
    m = re.search(r"^ 1\. step (\d+)", r.stdout, flags=re.M)
    if r.returncode != 0 or not m or not html_path.exists():
        print("example_view: diff --html failed"); return
    step = int(m.group(1))
    page = html_path.read_text(encoding="utf-8")
    inject = """<style>
h1,.meta,details,h2,ol.rank,table.patch{display:none!important}
body{margin:0;padding:0}
table.al{table-layout:fixed;width:100%}
table.al td{font-size:14px;padding:5px 10px;line-height:1.35}
table.al td.n{text-align:right;color:#777}
.reason{font-size:14px}
</style>
<script>window.addEventListener('load',function(){
 var t=document.querySelector('table.al');var cg=document.createElement('colgroup');
 cg.innerHTML='<col style="width:44px"><col><col style="width:44px"><col>';t.insertBefore(cg,t.firstChild);
 var e=document.getElementById('fSTEP');var r=e.getBoundingClientRect();
 var tops=[];document.querySelectorAll('table.al tr').forEach(function(tr){tops.push(Math.round(tr.getBoundingClientRect().top+window.scrollY));});
 document.title='Y='+Math.round(r.top+window.scrollY)+';H='+document.documentElement.scrollHeight+';T='+tops.join(',');});</script>
""".replace("STEP", str(step))
    page = page.replace("</head>", inject + "</head>", 1) if "</head>" in page else inject + page
    tmp = Path(tempfile.mkdtemp(prefix="forkpoint_view_"))
    strip_html = tmp / "strip.html"; strip_html.write_text(page, encoding="utf-8")
    url = strip_html.resolve().as_uri()
    W, SCALE, ABOVE, HEIGHT = 1720, 1.4, 120, 290          # CSS px, device scale, rows above the step, strip height
    base = [chrome(), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--virtual-time-budget=3000"]
    dom = subprocess.run(base + [f"--window-size={W},800", "--dump-dom", url], capture_output=True, text=True).stdout
    m = re.search(r"<title>Y=(\d+);H=(\d+);T=([\d,]*)</title>", dom)
    if not m:
        print("example_view: could not locate the step in the rendered page"); return
    y, h = int(m.group(1)), int(m.group(2))
    tops = sorted(int(x) for x in m.group(3).split(",") if x)
    full = tmp / "full.png"
    subprocess.run(base + [f"--force-device-scale-factor={SCALE}", f"--window-size={W},{min(h, 16000)}",
                           f"--screenshot={full}", url], capture_output=True)
    if not full.exists():
        print("example_view: screenshot failed"); return
    im = Image.open(full)
    # Crop on row boundaries. The DOM dump and the scaled screenshot lay out a few pixels apart, so the
    # separators are read off the screenshot itself: the 1px #eee line under every row of the table.
    rgb = im.convert("RGB"); px = rgb.load(); w = rgb.size[0]
    def separator(yy: int) -> bool:
        hits = sum(1 for x in range(60, w, 40) if all(abs(c - 238) <= 8 for c in px[x, yy]))
        return hits > (w // 40) * 0.5
    lo, hi = int(max(0, y - ABOVE - 60) * SCALE), int(min(rgb.size[1] - 1, (y + HEIGHT + 60) * SCALE))
    seps = [yy for yy in range(lo, hi) if separator(yy)]
    seps = [s_ for i, s_ in enumerate(seps) if i == 0 or s_ - seps[i - 1] > 3]      # one line per separator
    want_top = int((y - ABOVE) * SCALE)
    top_px = max([s_ + 1 for s_ in seps if s_ + 1 <= want_top] or [want_top])
    want_bottom = top_px + int(HEIGHT * SCALE)
    bottom_px = max([s_ + 1 for s_ in seps if s_ + 1 <= want_bottom] or [want_bottom])
    crop = im.crop((0, top_px, im.size[0], bottom_px))
    print(f"example_view: step {step} at y={y} css px, {len(seps)} separators found, strip {top_px}-{bottom_px} px")
    png = out_dir / f"{pair_id}.view.png"; crop.save(png)
    v["example_view"] = img_tag(png, f"Forkpoint's side-by-side view of {pair_id}, centred on step {step}")
    v["example_view_step"] = str(step)


def build_figures() -> None:
    for suite in ("a3", "a4"):
        score = REPO / "results" / "score" / suite
        if not (score / "summary.csv").exists():
            print(f"figures: no {score}/summary.csv, skipped")
            continue
        out = FIGS / suite
        out.mkdir(parents=True, exist_ok=True)
        extra = ["--dev-score-dir", str(REPO / "results" / "score" / "a3")] if suite == "a4" else []
        r = sh([str(PY), str(REPO / "scripts" / "figures.py"), "--score-dir", str(score),
                "--fit-dir", str(REPO / "results" / "fit"), "--out", str(out), *extra])
        print(r.stdout.strip() or r.stderr.strip()[-400:])


def render(html: Path, no_pdf: bool) -> None:
    b = chrome()
    if no_pdf or not b:
        print("pdf: skipped" + ("" if b else " (no Chrome/Chromium found)"))
        return
    pdf, png = POSTER / "poster.pdf", POSTER / "poster_preview.png"
    common = [b, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--no-pdf-header-footer"]
    r = sh(common + [f"--print-to-pdf={pdf}", str(html)], timeout=180)
    info = sh(["pdfinfo", str(pdf)]).stdout if shutil.which("pdfinfo") else ""
    size = re.search(r"Page size:\s+([\d.]+) x ([\d.]+) pts", info)
    pages = re.search(r"Pages:\s+(\d+)", info)
    if size:
        w, h = float(size.group(1)) / 72, float(size.group(2)) / 72
        ok = abs(w - PAGE_IN[0]) < 0.05 and abs(h - PAGE_IN[1]) < 0.05 and pages and pages.group(1) == "1"
        print(f"pdf: {pdf} {w:.2f} x {h:.2f} in, {pages.group(1) if pages else '?'} page(s) -> {'OK' if ok else 'CHECK'}")
    else:
        print("pdf: written, size not verified (pdfinfo missing?)", r.stderr[-200:])
    # overflow markers, via the page's own script
    win = f"--window-size={PAGE_IN[0] * 96},{PAGE_IN[1] * 96}"
    dom = sh(common + ["--dump-dom", win, str(html)], timeout=180).stdout
    m = re.search(r'data-overflow="([^"]*)"', dom)
    print("overflow:", m.group(1) if m else "unknown (script did not run)")
    # preview: rendered from the PDF itself when pdftoppm is available (what the printer gets), else a screenshot
    big = POSTER / "poster_preview_full.png"
    if shutil.which("pdftoppm") and pdf.exists():
        r = sh(["pdftoppm", "-r", "64", "-png", "-singlefile", str(pdf), str(png.with_suffix(""))], timeout=180)
        if r.returncode == 0 and png.exists():
            from PIL import Image
            im = Image.open(png)
            print(f"preview: {png} {im.size[0]}x{im.size[1]} (from the PDF)")
            return
    sh(common + [f"--screenshot={big}", win, str(html)], timeout=180)
    try:
        from PIL import Image
        im = Image.open(big)
        im.thumbnail((PAGE_IN[0] * 64, PAGE_IN[1] * 64))
        im.save(png)
        big.unlink()
        print(f"preview: {png} {im.size[0]}x{im.size[1]}")
    except Exception as e:   # pillow missing: keep the full-size screenshot
        if big.exists():
            big.rename(png)
        print(f"preview: {png} (full size; {e})")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-pdf", action="store_true")
    ap.add_argument("--no-figures", action="store_true", help="do not re-run scripts/figures.py")
    args = ap.parse_args()
    if not args.no_figures:
        build_figures()
    v: dict = {}
    dev_values(v)
    heldout_values(v)
    condense_ratio(v)
    pilot_line(v)
    pooled_values(v)
    trace_values(v)
    example_answer(v)
    example_view(v)
    dev_fig = FIGS / "a3" / "development_ablations.png"
    v["fig_dev"] = figure_or_pending(dev_fig, "Development ablations", "PENDING")
    v["protocol_commit"] = git("rev-list", "--max-parents=0", "HEAD")[:7] or "d5bbba0"
    v["frozen_commit"] = git("rev-parse", "--short", "frozen") or "13ce65c"
    v["protocol_date"] = git("log", "-1", "--format=%ad", "--date=short", v["protocol_commit"]) or PENDING
    v["frozen_date"] = git("log", "-1", "--format=%ad", "--date=short", "frozen") or PENDING
    rev = git("rev-parse", "--short", "HEAD") or "no-git"
    dirty = "+dirty" if git("status", "--porcelain", "forkpoint", "prompts", "results/fit/config.json") else ""
    v["build_stamp"] = f"{dt.datetime.now():%Y-%m-%d %H:%M} at {rev}{dirty}"
    html = TEMPLATE.read_text(encoding="utf-8")
    used = set(re.findall(r"{{(\w+)}}", html))
    missing = sorted(used - set(v))
    if missing:
        sys.exit(f"template placeholders without a value: {missing}")
    for k, val in v.items():
        html = html.replace("{{" + k + "}}", str(val))
    out = POSTER / "poster.html"
    out.write_text(html, encoding="utf-8")
    pend = [k for k in used if PENDING in str(v[k]) or "PENDING" in str(v[k])]
    print(f"wrote {out} ({out.stat().st_size // 1024} KB); PENDING placeholders: {sorted(pend) or 'none'}")
    render(out, args.no_pdf)


if __name__ == "__main__":
    main()
