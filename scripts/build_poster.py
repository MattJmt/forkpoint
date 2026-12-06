#!/usr/bin/env python3
"""Build the poster from the result files: fill poster/poster.template.html, render PDF and preview.

    .venv/bin/python scripts/build_poster.py [--no-pdf] [--no-figures]

Reads   results/score/a3/{summary.csv,timing.csv}, results/fit/table.csv, results/fit/sweep/summary.csv,
        results/score/a4/{summary.csv,timing.csv} (optional: PENDING markers when absent),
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
    v["heldout_fig_note"] = "" if headline_png.exists() else "(figure pending)"
    if not summ:
        v["heldout_table"] = f'<p class="big">{PENDING}: held-out scoring runs after the blind labels are saved.</p>'
        v["claim_verdict"] = PENDING
        v["samples_note"] = f"Model samples per cell: {PENDING}."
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
            '<th class="n">median $/pair</th></tr>']
    for key, label in want:
        r = by.get(key)
        if not r:
            rows.append(f'<tr><td>{label}</td><td class="n" colspan="4">{PENDING}</td></tr>')
            continue
        ci = f"{pct(r['top3_lo'])}&ndash;{pct(r['top3_hi'])}"
        cost = f"{float(r['median_cost_usd']):.2f}" if r.get("median_cost_usd") not in (None, "") else PENDING
        cls = ' class="hl"' if key == "forkpoint" else ""
        rows.append(f'<tr{cls}><td>{label}</td><td class="n">{pct(r["top1_rate"])}</td><td class="n">{pct(r["top3_rate"])}</td>'
                    f'<td class="n">{ci}</td><td class="n">{cost}</td></tr>')
    rows.append("</table>")
    v["heldout_table"] = "\n".join(rows)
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
    v["ho_textdiff_top3"] = rate("forkpoint:textdiff", "top3_rate")
    v["ho_opus_b2_top3"] = rate("model:opus:B2", "top3_rate")
    files = [(float(r["file_top3_rate"]), r.get("file_top3_n")) for r in by.values()
             if r.get("file_top3_rate") not in (None, "") and not r["method"].startswith("forkpoint:")]
    if files:
        v["ho_file_min"], v["ho_file_max"] = pct(min(x for x, _ in files)), pct(max(x for x, _ in files))
        v["ho_file_n"] = files[0][1] or PENDING
    else:
        v["ho_file_min"] = v["ho_file_max"] = v["ho_file_n"] = PENDING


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
    if lab:
        med_s, capped = summary(lab)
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
                            f"{lab['label_lo']}&ndash;{lab['label_hi']}; the labelled step is Forkpoint's rank "
                            f"{lab['label_rank'] or '&ndash;'}.")


def build_figures() -> None:
    for suite in ("a3", "a4"):
        score = REPO / "results" / "score" / suite
        if not (score / "summary.csv").exists():
            print(f"figures: no {score}/summary.csv, skipped")
            continue
        out = FIGS / suite
        out.mkdir(parents=True, exist_ok=True)
        r = sh([str(PY), str(REPO / "scripts" / "figures.py"), "--score-dir", str(score),
                "--fit-dir", str(REPO / "results" / "fit"), "--out", str(out)])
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
    # preview
    big = POSTER / "poster_preview_full.png"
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
    example_answer(v)
    dev_fig = FIGS / "a3" / "development_ablations.png"
    v["fig_dev"] = figure_or_pending(dev_fig, "Development ablations", "PENDING")
    v["protocol_commit"] = git("rev-list", "--max-parents=0", "HEAD")[:7] or "d5bbba0"
    v["frozen_commit"] = git("rev-parse", "--short", "frozen") or "13ce65c"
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
