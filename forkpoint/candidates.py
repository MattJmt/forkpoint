"""Candidate divergences: steps of the failing run where it may have gone wrong.

Four kinds, as in the proposal (Section 5), each from one signal group:

    file_state   an edit to a file that only one final patch changes
    outcomes     a pair of aligned steps with the same action but different outcomes
    actions      the start of an unmatched stretch of at least k steps
    phase        a phase event: an exhausted budget, or repeated exploration after a hand-off

Every candidate names one step of the failing run and carries a one-line reason. Ranking is in
rank.py. Nothing here calls a model, and the same input always gives the same output.
"""
from __future__ import annotations

from dataclasses import dataclass

from .align import SAME, Alignment
from .config import Config
from .signature import BUDGET_REASONS, EDIT, EXPLORE, Signature, in_repo, stop_reason_by_attempt
from .trace import Trace


@dataclass(frozen=True)
class Candidate:
    step: int                        # step number in the failing run
    kind: str                        # a key of config.GROUP
    reason: str
    files: tuple[str, ...] = ()      # the files it concerns, for the patch bonus


# --------------------------------------------------------------------------- final patches

def patch_files(text: str) -> dict[str, tuple[str, ...]]:
    """A unified diff -> {file: its added and removed lines}."""
    files: dict[str, list[str]] = {}
    cur: str | None = None
    in_hunk = False
    for line in (text or "").splitlines():
        if line.startswith("diff --git "):
            rest = line[len("diff --git "):]
            cut = rest.rfind(" b/")
            cur = rest[cut + 3:] if cut >= 0 else rest.split()[-1]
            files.setdefault(cur, [])
            in_hunk = False
        elif cur is None:
            continue
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk:
            if line[:1] in "+-":
                files[cur].append(line.rstrip())
        elif line.startswith(("Binary files", "GIT binary patch", "new file", "deleted file", "rename ")):
            files[cur].append(line.rstrip())
    return {f: tuple(v) for f, v in files.items()}


@dataclass(frozen=True)
class PatchDiff:
    pass_only: tuple[str, ...]       # files only the passing patch changes
    fail_only: tuple[str, ...]       # files only the failing patch changes
    both_differ: tuple[str, ...]     # files both change, with different content
    both_same: tuple[str, ...]

    @property
    def differing(self) -> frozenset[str]:
        return frozenset(self.pass_only + self.fail_only + self.both_differ)


def compare_patches(pass_patch: str, fail_patch: str) -> PatchDiff:
    p, f = patch_files(pass_patch), patch_files(fail_patch)
    both = sorted(set(p) & set(f))
    return PatchDiff(pass_only=tuple(sorted(set(p) - set(f))), fail_only=tuple(sorted(set(f) - set(p))),
                     both_differ=tuple(x for x in both if p[x] != f[x]),
                     both_same=tuple(x for x in both if p[x] == f[x]))


# --------------------------------------------------------------------------- helpers

def label(sig: Signature) -> str:
    verb = sig.verb.split("#", 1)[0]
    shown = " ".join(sig.targets[:2]) + (" ..." if len(sig.targets) > 2 else "")
    return f"{verb} {shown}".strip()


def edit_steps(sigs: list[Signature]) -> dict[str, list[int]]:
    """file -> the steps that edit it, in order."""
    out: dict[str, list[int]] = {}
    for s in sigs:
        if s.category == EDIT:
            for t in s.targets:
                out.setdefault(t, []).append(s.n)
    return out


# --------------------------------------------------------------------------- the four kinds

def file_state_candidates(sp: list[Signature], sf: list[Signature], alignment: Alignment,
                          patches: PatchDiff) -> list[Candidate]:
    out: list[Candidate] = []
    if not sf:
        return out
    edits_p, edits_f = edit_steps(sp), edit_steps(sf)
    for x in patches.fail_only:
        if x in edits_f:
            out.append(Candidate(edits_f[x][0], "edit_fail_only",
                                 f"first edit to {x}, which only the failing run's final patch changes", (x,)))
    col_of_p = alignment.column_of_passing()
    for x in patches.pass_only:
        if x in edits_f:
            out.append(Candidate(edits_f[x][-1], "edit_pass_only",
                                 f"last edit to {x}; the failing run's final patch leaves it unchanged, "
                                 f"the passing patch changes it", (x,)))
        elif x in edits_p:
            j = edits_p[x][0]
            here = next((c.f for c in alignment.columns[col_of_p[j]:] if c.f is not None), sf[-1].n)
            out.append(Candidate(here, "edit_pass_only",
                                 f"the passing run starts editing {x} at this point (its step {j}); "
                                 f"the failing run never edits it", (x,)))
    for x in patches.both_differ:
        if x in edits_f:
            out.append(Candidate(edits_f[x][0], "edit_differs",
                                 f"first edit to {x}, which both final patches change, but differently", (x,)))
    return out


def outcome_candidates(sp: list[Signature], sf: list[Signature], alignment: Alignment) -> list[Candidate]:
    out: list[Candidate] = []
    by_p, by_f = {s.n: s for s in sp}, {s.n: s for s in sf}
    for c in alignment.columns:
        if c.kind != SAME:
            continue
        a, b = by_p[c.p], by_f[c.f]
        if a.outcome.kind == b.outcome.kind or not (a.outcome.bad or b.outcome.bad):
            continue
        kind = "outcome_worse" if b.outcome.bad and not a.outcome.bad else "outcome_differs"
        out.append(Candidate(b.n, kind, f"`{label(b)}` {b.outcome.describe()} here; the same action "
                                        f"{a.outcome.describe()} in the passing run (its step {a.n})", b.targets))
    return out


def unmatched_stretches(alignment: Alignment, n_failing: int, k: int) -> list[tuple[int, int]]:
    """(first step, last step) of every run of at least k consecutive unmatched failing steps."""
    unmatched = set(alignment.unmatched_failing())
    out, start = [], None
    for n in range(1, n_failing + 2):
        if n in unmatched:
            start = n if start is None else start
        elif start is not None:
            if n - start >= k:
                out.append((start, n - 1))
            start = None
    return out


def unmatched_candidates(sf: list[Signature], alignment: Alignment, k: int) -> list[Candidate]:
    out: list[Candidate] = []
    by_f = {s.n: s for s in sf}
    for i, (lo, hi) in enumerate(unmatched_stretches(alignment, len(sf), k)):
        files = sorted({t for n in range(lo, min(hi, lo + k - 1) + 1) for t in by_f[n].targets})
        out.append(Candidate(lo, "unmatched_first" if i == 0 else "unmatched_later",
                             f"start of {hi - lo + 1} steps (steps {lo}-{hi}) with no counterpart in the passing run",
                             tuple(files)))
    return out


def phase_candidates(passing: Trace, failing: Trace, sf: list[Signature], cfg: Config) -> list[Candidate]:
    out: list[Candidate] = []
    # an attempt that runs out of budget where the passing run's attempt did not
    reasons_p, reasons_f = stop_reason_by_attempt(passing), stop_reason_by_attempt(failing)
    for attempt, reason in sorted(reasons_f.items()):
        if reason not in BUDGET_REASONS or reasons_p.get(attempt) in BUDGET_REASONS:
            continue
        last = max(s.n for s in sf if s.attempt == attempt)
        other = reasons_p.get(attempt)
        other = f"ends on {other}" if other else "logs no such stop"
        out.append(Candidate(last, "budget", f"attempt {attempt} ends here on {reason}; "
                                             f"the passing run's attempt {attempt} {other}"))
    # repeated exploration right after a hand-off (a new attempt or a change of model)
    for prev, cur in zip(sf, sf[1:]):
        if cur.attempt != prev.attempt:
            what = f"attempt {cur.attempt} starts"
        elif cur.tier != prev.tier:
            what = f"hand-off from {prev.tier} to {cur.tier}"
        else:
            continue
        seen = {t for s in sf[:cur.n - 1] if s.category == EXPLORE for t in s.targets if t != "." and in_repo(t)}
        window = sf[cur.n - 1:cur.n - 1 + cfg.reexplore_window]
        repeats = [s for s in window if s.category == EXPLORE and any(t in seen for t in s.targets)]
        if len(repeats) >= cfg.reexplore_min:
            out.append(Candidate(cur.n, "reexplore", f"{what} here, and {len(repeats)} of the next {len(window)} "
                                                     f"steps explore files the run had already explored"))
    return out


def candidates(passing: Trace, failing: Trace, sp: list[Signature], sf: list[Signature], alignment: Alignment,
               patches: PatchDiff, cfg: Config) -> list[Candidate]:
    """Every candidate from the signal groups switched on in `cfg`, in a fixed order."""
    out: list[Candidate] = []
    if "file_state" in cfg.signals:
        out += file_state_candidates(sp, sf, alignment, patches)
    if "outcomes" in cfg.signals:
        out += outcome_candidates(sp, sf, alignment)
    if "actions" in cfg.signals:
        out += unmatched_candidates(sf, alignment, cfg.k)
    if "phase" in cfg.signals:
        out += phase_candidates(passing, failing, sf, cfg)
    return sorted(out, key=lambda c: (c.step, c.kind, c.reason))
