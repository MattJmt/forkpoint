"""Text views of a pair for the model baseline (docs/protocol.md, "Opus conditions").

`render_full` lists every step of one trace in full (B1 and B2). `condense` keeps only the
stretches where the failing run diverges from the passing run, with a few aligned steps of context
on either side, and the passing run's steps aligned next to them (B3). Both use the step numbers
of `trace.render`, so every condition and every label refer to the same numbers.

The condensed view carries no candidate, rank or reason from Forkpoint: only which stretches it
marks as divergent. The model does its own diagnosis on them.
"""
from __future__ import annotations

from dataclasses import dataclass

from .align import DIFF, NEAR, ONLY, SAME, Alignment
from .rank import Diagnosis
from .signature import Signature
from .trace import Trace, render, render_step


def listing(trace: Trace) -> tuple[dict[int, str], dict[int, list[str]], list[str]]:
    """`render` split per step: step -> its line, step -> the marker lines just before it, trailing lines."""
    lines: dict[int, str] = {}
    markers: dict[int, list[str]] = {}
    pending: list[str] = []
    for line in render(trace, width=10_000).splitlines():
        head = line[:4].strip()
        if head.isdigit() and line[4:6] == "  ":
            n = int(head)
            lines[n], markers[n], pending = line, pending, []
        else:
            pending.append(line)
    return lines, markers, pending


def render_full(trace: Trace) -> str:
    """Every step in full (arguments and the whole result), with the attempt, model and stop markers."""
    _, markers, trailing = listing(trace)
    out: list[str] = []
    for s in trace.steps:
        out += markers.get(s.n, [])
        out.append(render_step(s))
        out.append("")
    out += trailing
    return "\n".join(out)


@dataclass
class Stretch:
    lo: int                 # first column index (inclusive)
    hi: int                 # last column index (inclusive)
    f_steps: list[int]
    p_steps: list[int]


@dataclass
class Condensed:
    text: str
    stretches: list[Stretch]
    n_fail: int
    n_pass: int
    shown_fail: int
    shown_pass: int
    context: int


def _blocks(sorted_ints: list[int]) -> list[list[int]]:
    blocks: list[list[int]] = []
    for i in sorted_ints:
        if blocks and i == blocks[-1][-1] + 1:
            blocks[-1].append(i)
        else:
            blocks.append([i])
    return blocks


def select_failing(d: Diagnosis, context: int) -> set[int]:
    """Failing steps to show: unmatched steps and candidate steps, each with `context` steps either side."""
    n = len(d.failing)
    core = set(d.alignment.unmatched_failing()) | {c.step for c in d.candidates}
    return {x for s in core for x in range(s - context, s + context + 1) if 1 <= x <= n}


def select_stretches(alignment: Alignment, chosen: set[int]) -> list[Stretch]:
    """Contiguous column ranges holding the chosen failing steps, widened over neighbouring passing-only columns."""
    cols = alignment.columns
    idx = sorted(i for i, c in enumerate(cols) if c.f is not None and c.f in chosen)
    ranges: list[list[int]] = []
    for block in _blocks(idx):
        lo, hi = block[0], block[-1]
        while lo - 1 >= 0 and cols[lo - 1].f is None:
            lo -= 1
        while hi + 1 < len(cols) and cols[hi + 1].f is None:
            hi += 1
        if ranges and lo <= ranges[-1][1] + 1:
            ranges[-1][1] = max(ranges[-1][1], hi)
        else:
            ranges.append([lo, hi])
    out = []
    for lo, hi in ranges:
        part = cols[lo:hi + 1]
        out.append(Stretch(lo, hi, [c.f for c in part if c.f is not None], [c.p for c in part if c.p is not None]))
    return out


def _span(steps: list[int]) -> str:
    if not steps:
        return "none"
    return f"{steps[0]}" if steps[0] == steps[-1] else f"{steps[0]}-{steps[-1]}"


def _omitted_note(alignment: Alignment, lo: int, hi: int) -> str:
    """Describe columns lo..hi (inclusive) that are left out."""
    part = alignment.columns[lo:hi + 1]
    if not part:
        return ""
    f = [c.f for c in part if c.f is not None]
    p = [c.p for c in part if c.p is not None]
    p_only = sum(1 for c in part if c.f is None)
    bits = []
    if f:
        bits.append(f"failing steps {_span(f)} ({len(f)} steps, each with a same-action counterpart)")
    if p:
        extra = f", {p_only} of them with no counterpart in the failing run" if p_only else ""
        bits.append(f"passing steps {_span(p)} ({len(p)} steps{extra})")
    return "[omitted: " + " and ".join(bits) + "]"


def _excerpt(text: str, limit: int) -> list[str]:
    text = text.rstrip()
    if len(text) > limit:
        text = text[:limit].rstrip() + f" … [{len(text) - limit} more characters]"
    return ["        | " + ln for ln in text.splitlines()] if text else []


def condense(d: Diagnosis, passing: Trace, failing: Trace, context: int = 3, excerpt: int = 600) -> Condensed:
    al = d.alignment
    sig_p: dict[int, Signature] = {s.n: s for s in d.passing}
    sig_f: dict[int, Signature] = {s.n: s for s in d.failing}
    step_p = {s.n: s for s in passing.steps}
    step_f = {s.n: s for s in failing.steps}
    lines_p, markers_p, trailing_p = listing(passing)
    lines_f, markers_f, trailing_f = listing(failing)

    stretches = select_stretches(al, select_failing(d, context))
    counts = al.counts()
    shown_f = sum(len(s.f_steps) for s in stretches)
    shown_p = sum(len(s.p_steps) for s in stretches)
    n_f, n_p = len(failing.steps), len(passing.steps)

    out = [f"Summary: the passing run has {n_p} steps and the failing run {n_f}. "
           f"{counts['match'] + counts['similar']} failing steps have a counterpart in the passing run "
           f"({counts['match']} the same action, {counts['similar']} a similar one); "
           f"{counts['mismatch'] + counts['fail_only']} do not. "
           f"{counts['pass_only']} passing steps have no counterpart in the failing run.",
           f"Shown below: {len(stretches)} stretch(es), {shown_f} of the {n_f} failing steps and "
           f"{shown_p} of the {n_p} passing steps. Everything else is omitted.", ""]

    def line(prefix: str, lines: dict[int, str], n: int) -> str:
        return f"{prefix} {lines[n]}"

    prev_hi = -1
    for i, st in enumerate(stretches, 1):
        note = _omitted_note(al, prev_hi + 1, st.lo - 1)
        out.append(f"### Stretch {i} of {len(stretches)}: failing steps {_span(st.f_steps)}, "
                   f"passing steps {_span(st.p_steps)}")
        if note:
            out.append(note)
        for c in al.columns[st.lo:st.hi + 1]:
            if c.p is not None:
                for m in markers_p.get(c.p, []):
                    out.append(f"P {m}")
            if c.f is not None:
                for m in markers_f.get(c.f, []):
                    out.append(f"F {m}")
            if c.f is not None and c.p is not None:
                of, op = sig_f[c.f].outcome, sig_p[c.p].outcome
                if c.kind == SAME:
                    if of.kind == op.kind:
                        out.append(line("F", lines_f, c.f) + f"   | same action as P {c.p}, same kind of result")
                    else:
                        out.append(line("F", lines_f, c.f) + f"   | same action as P {c.p}, but a different result:")
                        out += _excerpt(step_f[c.f].result, excerpt) if of.bad else []
                        out.append(line("P", lines_p, c.p))
                        out += _excerpt(step_p[c.p].result, excerpt) if op.bad else []
                    continue
                tag = (f"similar to P {c.p} (same kind of action, overlapping files)" if c.kind == NEAR
                       else f"aligned with P {c.p}, which is a different action")
                out.append(line("F", lines_f, c.f) + f"   | {tag}")
                out += _excerpt(step_f[c.f].result, excerpt) if of.bad else []
                out.append(line("P", lines_p, c.p))
                out += _excerpt(step_p[c.p].result, excerpt) if op.bad else []
            elif c.f is not None:
                out.append(line("F", lines_f, c.f) + "   | no counterpart in the passing run")
                out += _excerpt(step_f[c.f].result, excerpt) if sig_f[c.f].outcome.bad else []
            else:
                out.append(line("P", lines_p, c.p) + "   | passing run only: no counterpart in the failing run")
                out += _excerpt(step_p[c.p].result, excerpt) if sig_p[c.p].outcome.bad else []
        out.append("")
        prev_hi = st.hi
    note = _omitted_note(al, prev_hi + 1, len(al.columns) - 1)
    if note:
        out.append(note)
    for t in trailing_p:
        out.append(f"P {t}")
    for t in trailing_f:
        out.append(f"F {t}")
    return Condensed("\n".join(out).rstrip() + "\n", stretches, n_f, n_p, shown_f, shown_p, context)
