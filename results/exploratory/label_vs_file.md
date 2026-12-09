# Labelled step vs causal file (post hoc, exploratory)

Held-out pairs where the transplant check found a causal file. Forkpoint is deterministic, models use their first sample.

| method | pairs | label in top 3 | file in top 3 | missed label | missed label but named file |
|---|---|---|---|---|---|
| Forkpoint (alignment) | 7 | 3 | 5 | 4 | 3 |
| Forkpoint (line diff) | 7 | 2 | 4 | 5 | 3 |
| Opus 5.5, failing run only | 7 | 2 | 5 | 5 | 5 |
| Opus 5.5, both runs | 7 | 2 | 5 | 5 | 5 |
| Opus 5.5, windows | 7 | 1 | 5 | 6 | 5 |
| Fable 5.2, both runs | 7 | 1 | 5 | 6 | 5 |
| Fable 5.2, windows | 7 | 2 | 5 | 5 | 4 |
| Haiku 5.5, both runs | 7 | 1 | 5 | 6 | 5 |
| Haiku 5.5, windows | 7 | 2 | 6 | 5 | 4 |
