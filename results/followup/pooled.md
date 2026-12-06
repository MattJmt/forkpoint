# Pooled: main held-out (12) + follow-up pairs

| method | n | top-3 (top-1 for the trivial top-1 row) | Wilson 95% |
|---|---|---|---|
| Forkpoint v1 (frozen) | 24 | 7/24 (29%) | 15%–49% |
| plain text diff | 24 | 8/24 (33%) | 18%–53% |
| Opus 5.5 B2 | 24 | 7/24 (29%) | 15%–49% |
| Forkpoint v2 (post hoc on main, predicted on follow-up) | 24 | 10/24 (42%) | 24%–61% |
| trivial: the last step (top-1) | 24 | 11/24 (46%) | 28%–65% |
| trivial: the last three steps (top-3) | 24 | 13/24 (54%) | 35%–72% |
