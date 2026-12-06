"""The HTML view of one pair: the two runs aligned in two columns, with the ranked steps marked.

One self-contained file (inline CSS and JavaScript, no network). Matched stretches are collapsed
and open on a click; a click on a step shows it in full. The two final patches are shown side by
side, file by file, with the files that differ flagged. Imported only by the `diff` command.
"""
from __future__ import annotations

import html
from pathlib import Path

from .align import DIFF, NEAR, ONLY, SAME
from .rank import Diagnosis
from .runs import Pair, TaskRun
from .trace import Step, Trace, first_result_line, render_step, target

FOLD_MIN = 4          # matched columns in a row that collapse

CSS = """
body{font:14px/1.4 system-ui,sans-serif;margin:0;color:#111;background:#fff}
header{padding:12px 18px;border-bottom:1px solid #ccc}
h1{font-size:18px;margin:0 0 6px}h2{font-size:15px;margin:18px 18px 6px}
.meta{color:#444;font-size:13px}.meta b{color:#111}
table.al{border-collapse:collapse;width:100%;table-layout:fixed}
table.al td{vertical-align:top;padding:2px 8px;border-bottom:1px solid #eee;font-family:ui-monospace,monospace;font-size:12.5px;overflow-wrap:anywhere}
td.n{width:3.2em;color:#666;text-align:right}
td.p,td.f{width:50%}
tr.match{background:#fff}tr.similar{background:#f3f7ee}tr.mismatch{background:#fbeeee}
tr.gap-f{background:#fdeedd}tr.gap-p{background:#e8eef9}
tr.marker td{background:#e9e9e9;color:#333;font-family:system-ui,sans-serif;font-weight:600;font-size:12px}
tr.fold td{background:#f6f6f6;color:#444;cursor:pointer;font-style:italic;text-align:center}
tbody.folded tr.row{display:none}
.step{cursor:pointer}.full{display:none;white-space:pre-wrap;margin:6px 0 2px;padding:6px;background:#fafafa;border:1px solid #ddd;max-height:28em;overflow:auto;font-size:12px}
.step.open .full{display:block}
.tool{color:#555}.res{color:#222}.err{color:#a00;font-weight:600}
.badge{display:inline-block;min-width:1.4em;text-align:center;padding:0 5px;margin-right:6px;border-radius:9px;background:#111;color:#fff;font-weight:700;font-family:system-ui,sans-serif;font-size:12px}
.badge.low{background:#777}
.reason{display:block;margin-top:2px;padding:3px 6px;border-left:3px solid #111;background:#fff8d6;font-family:system-ui,sans-serif;font-size:12.5px}
tr.ranked td.f{outline:2px solid #111;outline-offset:-2px}
ol.rank{margin:4px 18px 12px;padding-left:1.4em}ol.rank li{margin:3px 0}
.legend span{display:inline-block;padding:1px 8px;margin-right:8px;border:1px solid #bbb;font-size:12px}
table.patch{border-collapse:collapse;width:100%;table-layout:fixed;margin:0 0 20px}
table.patch th,table.patch td{vertical-align:top;text-align:left;padding:4px 8px;border-top:1px solid #ddd;font-size:12.5px}
table.patch pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:0;font-size:11.5px;max-height:30em;overflow:auto}
.pass_only{color:#1d4f9c;font-weight:700}.fail_only{color:#a04000;font-weight:700}.both_differ{color:#8a0000;font-weight:700}.both_same{color:#666}
"""

JS = """
document.querySelectorAll('tr.fold').forEach(function(r){r.addEventListener('click',function(){r.parentNode.classList.toggle('folded');});});
document.querySelectorAll('.step').forEach(function(c){c.addEventListener('click',function(e){if(e.target.closest('.full'))return;c.classList.toggle('open');});});
"""


def _e(s) -> str:
    return html.escape(str(s), quote=True)


def _cell(step: Step, side: str, rank: dict[int, tuple[int, str]] | None = None) -> str:
    err = ' <span class="err">[error]</span>' if step.is_error else ""
    badge = reason = ""
    if rank and step.n in rank:
        i, why = rank[step.n]
        badge = f'<span class="badge{"" if i <= 3 else " low"}" title="rank {i}">{i}</span>'
        reason = f'<span class="reason">{_e(why)}</span>'
    return (f'<td class="{side} step" id="{side}{step.n}">{badge}<span class="tool">{_e(step.tool)}</span> '
            f'{_e(target(step)[:160])}<br><span class="res">→ {_e(first_result_line(step)[:200])}</span>{err}'
            f'{reason}<pre class="full">{_e(render_step(step))}</pre></td>')


def _marker_rows(prev: Step | None, cur: Step, side: str) -> list[str]:
    rows = []
    if prev is None or prev.attempt != cur.attempt:
        rows.append(f'<tr class="marker"><td colspan="4">{side}: attempt {cur.attempt} starts</td></tr>')
    if prev is None or prev.tier != cur.tier:
        rows.append(f'<tr class="marker"><td colspan="4">{side}: model {_e(cur.tier)}</td></tr>')
    return rows


def _grading(tr: TaskRun) -> str:
    bits = [f"final: {tr.outcome}, {tr.failing}/{tr.total} hidden tests failing"]
    for a in tr.attempts:
        bits.append(f"attempt {a['attempt']}: {a['failing']}/{a['total']} failing{' (resolved)' if a['resolved'] else ''}")
    return "; ".join(bits)


def split_patch(text: str) -> dict[str, str]:
    """A unified diff -> {file: its part of the diff}."""
    out: dict[str, list[str]] = {}
    cur = None
    for line in (text or "").splitlines():
        if line.startswith("diff --git "):
            rest = line[len("diff --git "):]
            cut = rest.rfind(" b/")
            cur = rest[cut + 3:] if cut >= 0 else rest.split()[-1]
            out.setdefault(cur, [])
        if cur is not None:
            out[cur].append(line)
    return {k: "\n".join(v) for k, v in out.items()}


def render_html(pair: Pair, d: Diagnosis, passing: Trace, failing: Trace, pass_patch: str, fail_patch: str) -> str:
    sp = {s.n: s for s in passing.steps}
    sf = {s.n: s for s in failing.steps}
    rank = {r.step: (i, r.reason) for i, r in enumerate(d.ranked, 1)}
    counts = d.alignment.counts()
    cols = d.alignment.columns

    rows: list[str] = []
    prev_p: Step | None = None
    prev_f: Step | None = None
    i = 0
    while i < len(cols):
        # a run of plain matches, long enough to fold, with no ranked step inside
        j = i
        while (j < len(cols) and cols[j].kind == SAME and cols[j].f not in rank
               and d.failing[cols[j].f - 1].outcome.kind == d.passing[cols[j].p - 1].outcome.kind):
            j += 1
        if j - i >= FOLD_MIN:
            body = []
            for c in cols[i:j]:
                body += _marker_rows(prev_p, sp[c.p], "passing") + _marker_rows(prev_f, sf[c.f], "failing")
                body.append(f'<tr class="row match"><td class="n">{c.p}</td>{_cell(sp[c.p], "p")}'
                            f'<td class="n">{c.f}</td>{_cell(sf[c.f], "f", rank)}</tr>')
                prev_p, prev_f = sp[c.p], sf[c.f]
            rows.append(f'<tbody class="folded"><tr class="fold"><td colspan="4">⋯ {j - i} matching steps '
                        f'(passing {cols[i].p}–{cols[j - 1].p}, failing {cols[i].f}–{cols[j - 1].f}); click to show</td></tr>'
                        + "".join(body) + "</tbody>")
            i = j
            continue
        c = cols[i]
        kind = {SAME: "match", NEAR: "similar", DIFF: "mismatch"}.get(c.kind, "gap-f" if c.p is None else "gap-p")
        pre = []
        if c.p is not None:
            pre += _marker_rows(prev_p, sp[c.p], "passing")
        if c.f is not None:
            pre += _marker_rows(prev_f, sf[c.f], "failing")
        left = f'<td class="n">{c.p}</td>{_cell(sp[c.p], "p")}' if c.p is not None else '<td class="n"></td><td class="p"></td>'
        right = f'<td class="n">{c.f}</td>{_cell(sf[c.f], "f", rank)}' if c.f is not None else '<td class="n"></td><td class="f"></td>'
        ranked = " ranked" if c.f in rank else ""
        rows.append("<tbody>" + "".join(pre) + f'<tr class="row {kind}{ranked}">{left}{right}</tr></tbody>')
        if c.p is not None:
            prev_p = sp[c.p]
        if c.f is not None:
            prev_f = sf[c.f]
        i += 1

    top = "".join(f'<li><a href="#f{r.step}"><b>step {r.step}</b></a> (score {r.score:.2f}, {_e(r.kind)}'
                  f'{", touches a differing file" if r.bonus else ""}): {_e(r.reason)}</li>' for r in d.ranked[:3])
    rest = "".join(f'<li><a href="#f{r.step}">step {r.step}</a> ({r.score:.2f}, {_e(r.kind)}): {_e(r.reason)}</li>'
                   for r in d.ranked[3:])

    pp, fp = split_patch(pass_patch), split_patch(fail_patch)
    status = {}
    for f in d.patches.pass_only:
        status[f] = "pass_only"
    for f in d.patches.fail_only:
        status[f] = "fail_only"
    for f in d.patches.both_differ:
        status[f] = "both_differ"
    for f in d.patches.both_same:
        status[f] = "both_same"
    label = {"pass_only": "only the passing patch", "fail_only": "only the failing patch",
             "both_differ": "both, differently", "both_same": "both, the same"}
    prow = "".join(
        f'<tr><td style="width:22%"><b>{_e(f)}</b><br><span class="{status.get(f, "")}">{label.get(status.get(f, ""), "")}</span></td>'
        f'<td style="width:39%"><pre>{_e(pp.get(f, "(not changed)"))}</pre></td>'
        f'<td style="width:39%"><pre>{_e(fp.get(f, "(not changed)"))}</pre></td></tr>'
        for f in sorted(set(pp) | set(fp), key=lambda x: ({"pass_only": 0, "fail_only": 1, "both_differ": 2}.get(status.get(x), 3), x)))

    p, f = pair.passing, pair.failing
    cfg = d.config
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Forkpoint: {_e(pair.id)}</title><style>{CSS}</style></head><body>
<header><h1>Forkpoint: {_e(pair.id)}</h1>
<div class="meta">Task {p.task}: <b>{_e(p.instance)}</b></div>
<div class="meta"><b>Passing run {_e(p.run)}</b> ({len(passing.steps)} steps): {_e(_grading(p))}</div>
<div class="meta"><b>Failing run {_e(f.run)}</b> ({len(failing.steps)} steps): {_e(_grading(f))}</div>
<div class="meta">Alignment ({_e(d.alignment.method)}, k={cfg.k}): {counts['match']} same, {counts['similar']} similar,
{counts['mismatch'] + counts['fail_only']} failing steps without a counterpart, {counts['mismatch'] + counts['pass_only']} passing steps without one.
Final patches differ in: {_e(", ".join(sorted(d.patches.differing)) or "no file")}.</div>
<div class="meta legend" style="margin-top:6px"><span style="background:#fff">same</span><span style="background:#f3f7ee">similar</span>
<span style="background:#fbeeee">different action</span><span style="background:#fdeedd">failing run only</span><span style="background:#e8eef9">passing run only</span>
<span><span class="badge">n</span>ranked step</span> — click a step for its full arguments and result; click a grey row to unfold matching steps.</div>
</header>
<h2>Where the failing run went wrong (top 3)</h2>
<ol class="rank">{top or "<li>no candidate steps</li>"}</ol>
{f'<details style="margin:0 18px 12px"><summary>{len(d.ranked) - 3} more ranked steps</summary><ol class="rank" start="4">{rest}</ol></details>' if rest else ""}
<h2>The two runs, aligned</h2>
<table class="al"><thead><tr><th colspan="2" style="text-align:left;padding:4px 8px">Passing run {_e(p.run)}</th>
<th colspan="2" style="text-align:left;padding:4px 8px">Failing run {_e(f.run)}</th></tr></thead>
{"".join(rows)}
</table>
<h2>Final patches, file by file</h2>
<table class="patch"><thead><tr><th>File</th><th>Passing run</th><th>Failing run</th></tr></thead>{prow or '<tr><td colspan="3">no patch</td></tr>'}</table>
<script>{JS}</script></body></html>
"""


def write_html(pair: Pair, d: Diagnosis, passing: Trace, failing: Trace, pass_patch: str, fail_patch: str,
               out: str | Path) -> Path:
    out = Path(out)
    out.write_text(render_html(pair, d, passing, failing, pass_patch, fail_patch), encoding="utf-8")
    return out
