"""Small statistics helpers: proportions with Wilson intervals, medians with censoring.

Standard library only. Nothing here reads a file.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

Z95 = 1.959963984540054


@dataclass(frozen=True)
class Proportion:
    hits: int
    n: int

    @property
    def rate(self) -> float | None:
        return self.hits / self.n if self.n else None

    def wilson(self, z: float = Z95) -> tuple[float, float] | None:
        """Wilson score interval for a binomial proportion; None when n is 0."""
        if not self.n:
            return None
        n, p = self.n, self.hits / self.n
        denom = 1 + z * z / n
        centre = (p + z * z / (2 * n)) / denom
        half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
        return (max(0.0, centre - half), min(1.0, centre + half))

    def row(self, prefix: str) -> dict:
        ci = self.wilson()
        return {f"{prefix}_hits": self.hits, f"{prefix}_n": self.n,
                f"{prefix}_rate": _r(self.rate), f"{prefix}_lo": _r(ci[0]) if ci else "",
                f"{prefix}_hi": _r(ci[1]) if ci else ""}


def _r(x: float | None, nd: int = 4) -> float | str:
    return "" if x is None else round(x, nd)


def proportion(values) -> Proportion:
    """Count the truthy values among those that are not None/blank."""
    vals = [v for v in values if v not in (None, "")]
    return Proportion(sum(1 for v in vals if v in (True, 1, "1", "True")), len(vals))


def median(xs: list[float]) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    m = len(s) // 2
    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2


def censored_median(values: list[float], censored: list[bool], cap: float) -> tuple[float | None, bool]:
    """Median of times where some observations are only known to exceed `cap`.

    Censored values are set to `cap` before sorting. The result is exact when fewer than half of the
    values are censored; otherwise the median itself is censored (True) and reported as ">= cap".
    """
    if not values:
        return None, False
    xs = [cap if c else min(v, cap) for v, c in zip(values, censored)]
    n_c = sum(censored)
    return median(xs), n_c * 2 >= len(xs)
