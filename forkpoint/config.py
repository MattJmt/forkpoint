"""Everything that can be tuned, in one place.

The defaults are priors, not fitted values. The weights and `k` are fitted on the development labels
and then frozen (docs/protocol.md). `signals`, `method` and `rule` exist for the ablations.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

SIGNALS = ("actions", "outcomes", "file_state", "phase")

# candidate kind -> the signal group it belongs to
GROUP = {
    "edit_pass_only": "file_state",    # a file only the passing patch changes
    "edit_fail_only": "file_state",    # a file only the failing patch changes
    "edit_differs": "file_state",      # a file both patches change, differently (not in the proposal)
    "outcome_worse": "outcomes",       # same action, and it goes wrong only in the failing run
    "outcome_differs": "outcomes",     # same action, different outcome, failing run not clearly worse
    "unmatched_first": "actions",      # start of the first unmatched stretch of at least k steps
    "unmatched_later": "actions",      # start of a later one (the proposal uses the first only)
    "reexplore": "phase",              # repeated exploration after a hand-off
    "budget": "phase",                 # an attempt that ends on an exhausted budget
}

DEFAULT_WEIGHTS = {
    "edit_pass_only": 3.5,
    "edit_fail_only": 3.0,
    "edit_differs": 1.5,
    "outcome_worse": 2.5,
    "outcome_differs": 1.0,
    "unmatched_first": 2.0,
    "unmatched_later": 1.0,
    "reexplore": 2.5,
    "budget": 2.0,
}


@dataclass(frozen=True)
class Config:
    k: int = 5                           # shortest unmatched stretch that counts
    weights: dict = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    patch_bonus: float = 1.5             # added when a candidate touches a file where the final patches differ
    test_file_factor: float = 0.5        # multiplies the weight of file candidates that concern test files only
    min_gap: int = 3                     # ranked steps are at least this far apart; closer ones are merged
    reexplore_window: int = 15           # steps looked at after a hand-off
    reexplore_min: int = 3               # repeated exploration steps in that window that make a candidate
    signals: tuple = SIGNALS             # signal groups in use
    method: str = "nw"                   # "nw" (alignment) or "textdiff" (plain diff of the raw tool calls)
    rule: str = "max"                    # "max": best candidate per step; "sum": add them; "earliest": step order

    def __post_init__(self):
        unknown = set(self.signals) - set(SIGNALS)
        if unknown:
            raise ValueError(f"unknown signal group(s) {sorted(unknown)}; choose from {SIGNALS}")
        if self.method not in ("nw", "textdiff"):
            raise ValueError("method must be nw or textdiff")
        if self.rule not in ("max", "sum", "earliest"):
            raise ValueError("rule must be max, sum or earliest")
        if set(self.weights) - set(GROUP):
            raise ValueError(f"unknown candidate kind(s) {sorted(set(self.weights) - set(GROUP))}")

    def weight(self, kind: str) -> float:
        return float(self.weights.get(kind, DEFAULT_WEIGHTS[kind]))

    def without(self, *groups: str) -> "Config":
        return replace(self, signals=tuple(s for s in self.signals if s not in groups))

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=1, sort_keys=True)

    @classmethod
    def from_dict(cls, d: dict) -> "Config":
        d = dict(d)
        if "signals" in d:
            d["signals"] = tuple(d["signals"])
        if "weights" in d:
            d["weights"] = {**DEFAULT_WEIGHTS, **d["weights"]}
        return cls(**d)

    @classmethod
    def load(cls, path: str | Path) -> "Config":
        return cls.from_dict(json.loads(Path(path).read_text()))
