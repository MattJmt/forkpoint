"""Rank the candidates of one pair, and the one-call entry point `diagnose`.

A candidate's score is the weight of its kind, plus a bonus if it touches a file where the two
final patches differ (proposal, Section 5). Steps are ordered by score, then by step number, so the
result is the same on every run. Ranked steps closer than `min_gap` to a better one are merged into
it: answers are scored with a window of two steps either side, so near-duplicates would waste places.
"""
from __future__ import annotations

from dataclasses import dataclass

from .align import Alignment, align, text_diff
from .candidates import Candidate, PatchDiff, candidates, compare_patches
from .config import GROUP, Config
from .runs import Pair
from .signature import Signature, is_test_path, load_trace, signatures
from .trace import Trace


@dataclass(frozen=True)
class Ranked:
    step: int
    score: float
    kind: str                         # the kind of its best candidate
    reason: str                       # that candidate's reason
    bonus: bool                       # touches a file where the final patches differ
    kinds: tuple[str, ...]            # every kind merged into this entry, best first


@dataclass
class Diagnosis:
    alignment: Alignment
    candidates: list[Candidate]
    ranked: list[Ranked]
    patches: PatchDiff
    passing: list[Signature]
    failing: list[Signature]
    config: Config

    def top(self, n: int = 3) -> list[Ranked]:
        return self.ranked[:n]


def score(c: Candidate, differing: frozenset[str], cfg: Config) -> tuple[float, bool]:
    w = cfg.weight(c.kind)
    if GROUP[c.kind] == "file_state" and c.files and all(is_test_path(f) for f in c.files):
        w *= cfg.test_file_factor
    bonus = "file_state" in cfg.signals and any(f in differing for f in c.files)
    return w + (cfg.patch_bonus if bonus else 0.0), bonus


def rank(cands: list[Candidate], differing: frozenset[str], cfg: Config) -> list[Ranked]:
    per_step: dict[int, list[tuple[float, bool, Candidate]]] = {}
    for c in cands:
        s, bonus = score(c, differing, cfg)
        per_step.setdefault(c.step, []).append((s, bonus, c))
    entries = []
    for step, items in per_step.items():
        items.sort(key=lambda it: (-it[0], it[2].kind, it[2].reason))
        best_score, _, best = items[0]
        total = sum(s for s, _, _ in items) if cfg.rule == "sum" else best_score
        kinds = tuple(dict.fromkeys(c.kind for _, _, c in items))
        entries.append(Ranked(step, round(total, 6), best.kind, best.reason, any(b for _, b, _ in items), kinds))
    if cfg.rule == "earliest":
        entries.sort(key=lambda r: r.step)
    else:
        entries.sort(key=lambda r: (-r.score, r.step))
    kept: list[Ranked] = []
    for r in entries:
        near = next((i for i, q in enumerate(kept) if abs(q.step - r.step) < cfg.min_gap), None)
        if near is None:
            kept.append(r)
        else:
            q = kept[near]
            kept[near] = Ranked(q.step, q.score, q.kind, q.reason, q.bonus,
                                tuple(dict.fromkeys(q.kinds + r.kinds)))
    return kept


def diagnose(passing: Trace, failing: Trace, pass_patch: str = "", fail_patch: str = "",
             cfg: Config | None = None) -> Diagnosis:
    """Align two runs of one task and rank the steps where the failing run may have gone wrong."""
    cfg = cfg or Config()
    sp, sf = signatures(passing), signatures(failing)
    alignment = text_diff(passing.steps, failing.steps) if cfg.method == "textdiff" else align(sp, sf)
    patches = compare_patches(pass_patch, fail_patch)
    cands = candidates(passing, failing, sp, sf, alignment, patches, cfg)
    return Diagnosis(alignment, cands, rank(cands, patches.differing, cfg), patches, sp, sf, cfg)


def diagnose_pair(pair: Pair, cfg: Config | None = None) -> Diagnosis:
    def patch(tr) -> str:
        return tr.patch_path.read_text(errors="replace") if tr.patch_path else ""
    return diagnose(load_trace(pair.passing.trace_path), load_trace(pair.failing.trace_path),
                    patch(pair.passing), patch(pair.failing), cfg)
