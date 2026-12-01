"""Align the steps of a passing run with the steps of a failing run.

`align` is global sequence alignment (Needleman-Wunsch) over step signatures with the proposal's
scores: +3 for the same tool and target, +1 for the same category with overlapping targets, and
-1 for a mismatch or a gap. `text_diff` is the ablation: a plain line diff of the raw tool calls.
Both return the same structure.

An alignment is a list of columns. A column pairs one passing step with one failing step, or holds
one step alone (a gap on the other side). Steps keep their order, and every step of both runs is
in exactly one column.
"""
from __future__ import annotations

import difflib
import json
from dataclasses import dataclass

from .signature import Signature, in_repo
from .trace import Step

MATCH, SIMILAR, MISMATCH, GAP = 3, 1, -1, -1

# column kinds
SAME = "match"          # same tool and target (+3)
NEAR = "similar"        # same category, overlapping targets (+1)
DIFF = "mismatch"       # paired by the alignment, but different actions (-1)
ONLY = "gap"            # one run only (-1)


@dataclass(frozen=True)
class Column:
    p: int | None       # step number in the passing run, or None
    f: int | None       # step number in the failing run, or None
    kind: str


@dataclass
class Alignment:
    columns: list[Column]
    score: int
    method: str         # "nw" or "textdiff"

    def partner(self) -> dict[int, int]:
        """failing step -> the passing step it is paired with (any paired kind)."""
        return {c.f: c.p for c in self.columns if c.f is not None and c.p is not None}

    def kind_of_failing(self) -> dict[int, str]:
        return {c.f: c.kind for c in self.columns if c.f is not None}

    def column_of_passing(self) -> dict[int, int]:
        return {c.p: i for i, c in enumerate(self.columns) if c.p is not None}

    def unmatched_failing(self) -> list[int]:
        """Failing steps with no counterpart: gaps, and steps paired with a different action."""
        return [c.f for c in self.columns if c.f is not None and c.kind in (ONLY, DIFF)]

    def counts(self) -> dict[str, int]:
        out = {SAME: 0, NEAR: 0, DIFF: 0, "pass_only": 0, "fail_only": 0}
        for c in self.columns:
            if c.kind == ONLY:
                out["pass_only" if c.f is None else "fail_only"] += 1
            else:
                out[c.kind] += 1
        return out


def targets_overlap(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    """Two target sets overlap if they share a path, or one path lies inside a directory of the other."""
    if not a or not b:
        return False
    if set(a) & set(b):
        return True
    for x in a:
        for y in b:
            if x.startswith(y + "/") or y.startswith(x + "/"):
                return True
            if (x == "." and in_repo(y)) or (y == "." and in_repo(x)):     # "." is the repository root
                return True
    return False


def pair_kind(a: Signature, b: Signature) -> str:
    if a.key == b.key:
        return SAME
    if a.category == b.category and targets_overlap(a.targets, b.targets):
        return NEAR
    return DIFF


_SCORE = {SAME: MATCH, NEAR: SIMILAR, DIFF: MISMATCH}


def align(passing: list[Signature], failing: list[Signature]) -> Alignment:
    """Needleman-Wunsch. Ties are broken the same way every time: pair, then failing-only, then passing-only."""
    n, m = len(passing), len(failing)
    cache: dict[tuple, str] = {}

    def kind(i: int, j: int) -> str:
        k = (passing[i].key, failing[j].key)
        if k not in cache:
            cache[k] = pair_kind(passing[i], failing[j])
        return cache[k]

    # score[i][j]: best score for the first i passing steps and the first j failing steps
    score = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        score[i][0] = i * GAP
    for j in range(1, m + 1):
        score[0][j] = j * GAP
    for i in range(1, n + 1):
        row, above = score[i], score[i - 1]
        for j in range(1, m + 1):
            row[j] = max(above[j - 1] + _SCORE[kind(i - 1, j - 1)], row[j - 1] + GAP, above[j] + GAP)

    columns: list[Column] = []
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0:
            k = kind(i - 1, j - 1)
            if score[i][j] == score[i - 1][j - 1] + _SCORE[k]:
                columns.append(Column(passing[i - 1].n, failing[j - 1].n, k))
                i, j = i - 1, j - 1
                continue
        if j > 0 and score[i][j] == score[i][j - 1] + GAP:
            columns.append(Column(None, failing[j - 1].n, ONLY))
            j -= 1
        else:
            columns.append(Column(passing[i - 1].n, None, ONLY))
            i -= 1
    columns.reverse()
    return Alignment(columns, score[n][m], "nw")


def raw_line(step: Step) -> str:
    """One step as one line of text: the tool and its arguments, nothing derived."""
    return f"{step.tool} {json.dumps(step.args, sort_keys=True, ensure_ascii=False)}"


def text_diff(passing: list[Step], failing: list[Step]) -> Alignment:
    """The ablation: a plain text diff of the raw tool calls, one line per step.

    Lines the diff calls equal become matched columns. Every other step stands alone. The diff knows
    nothing about tools, targets or categories.
    """
    a, b = [raw_line(s) for s in passing], [raw_line(s) for s in failing]
    columns: list[Column] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            columns += [Column(passing[i1 + d].n, failing[j1 + d].n, SAME) for d in range(i2 - i1)]
        else:
            columns += [Column(passing[i].n, None, ONLY) for i in range(i1, i2)]
            columns += [Column(None, failing[j].n, ONLY) for j in range(j1, j2)]
    score = sum(MATCH if c.kind == SAME else GAP for c in columns)
    return Alignment(columns, score, "textdiff")
