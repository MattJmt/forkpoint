# Scores: suite a4

Run 2026-12-06T22:42:00-05:00 on commit 9a2a41b+dirty; fitted configuration from /home/mj-seas/forkpoint/results/fit/config.json; primary aggregation over model samples: `first` (secondary: majority of 3, any of 3). 12 pair(s) scored: accuracy: 12.

## Headline (accuracy pairs; Wilson 95% intervals)

| method | n | top-1 | top-3 | top-3 95% CI | file top-1 | file top-3 | median cost (USD) | median input tokens | unparsed |
|---|---|---|---|---|---|---|---|---|---|
| fable:B2 | 12 | 8% | 25% | 9%-53% | 71% (7) | 71% (7) | 1.3352 | 159482 | 0 |
| fable:B3 | 12 | 8% | 25% | 9%-53% | 71% (7) | 71% (7) | 0.2361 | 19654 | 0 |
| forkpoint | 12 | 8% | 33% | 14%-61% | 43% (7) | 71% (7) | 0.0 | 0 | 0 |
| forkpoint:priors | 12 | 8% | 25% | 9%-53% | 57% (7) | 71% (7) | 0.0 | 0 | 0 |
| forkpoint:rule-earliest | 12 | 8% | 17% | 5%-45% | 43% (7) | 57% (7) | 0.0 | 0 | 0 |
| forkpoint:rule-sum | 12 | 17% | 42% | 19%-68% | 43% (7) | 71% (7) | 0.0 | 0 | 0 |
| forkpoint:strict | 12 | 8% | 17% | 5%-45% | 43% (7) | 71% (7) | 0.0 | 0 | 0 |
| forkpoint:textdiff | 12 | 0% | 33% | 14%-61% | 0% (7) | 57% (7) | 0.0 | 0 | 0 |
| forkpoint:without-actions | 12 | 8% | 25% | 9%-53% | 43% (7) | 57% (7) | 0.0 | 0 | 0 |
| forkpoint:without-file_state | 12 | 8% | 33% | 14%-61% | 29% (7) | 57% (7) | 0.0 | 0 | 0 |
| forkpoint:without-outcomes | 12 | 8% | 33% | 14%-61% | 43% (7) | 71% (7) | 0.0 | 0 | 0 |
| forkpoint:without-phase | 12 | 8% | 25% | 9%-53% | 43% (7) | 71% (7) | 0.0 | 0 | 0 |
| haiku:B2 | 12 | 8% | 17% | 5%-45% | 57% (7) | 71% (7) | 0.1076 | 194516 | 0 |
| haiku:B3 | 12 | 17% | 25% | 9%-53% | 71% (7) | 86% (7) | 0.0031 | 19385 | 0 |
| opus:B1 | 12 | 8% | 25% | 9%-53% | 71% (7) | 71% (7) | 0.6511 | 155992 | 0 |
| opus:B2 | 12 | 8% | 25% | 9%-53% | 71% (7) | 71% (7) | 1.3017 | 319522 | 0 |
| opus:B3 | 12 | 8% | 17% | 5%-45% | 71% (7) | 71% (7) | 0.1421 | 29278 | 0 |

Blank cells: no label (step accuracy) or no causal file from the transplant check (file accuracy) for those pairs. `n` in parentheses is the number of pairs the file-level rate is computed on.

## Secondary rows

| role | method | aggregation | n | top-1 | top-3 | file top-3 |
|---|---|---|---|---|---|---|
| accuracy | fable:B2 | any | 12 | 8% | 25% | 71% |
| accuracy | fable:B2 | majority | 12 | 8% | 25% | 71% |
| accuracy | fable:B2 | sample | 36 | 8% | 25% | 71% |
| accuracy | fable:B3 | any | 12 | 8% | 33% | 71% |
| accuracy | fable:B3 | majority | 12 | 8% | 25% | 71% |
| accuracy | fable:B3 | sample | 36 | 8% | 25% | 71% |
| accuracy | haiku:B2 | any | 12 | 8% | 33% | 71% |
| accuracy | haiku:B2 | majority | 12 | 8% | 25% | 71% |
| accuracy | haiku:B2 | sample | 36 | 8% | 25% | 71% |
| accuracy | haiku:B3 | any | 12 | 25% | 50% | 86% |
| accuracy | haiku:B3 | majority | 12 | 8% | 33% | 86% |
| accuracy | haiku:B3 | sample | 36 | 14% | 31% | 86% |
| accuracy | opus:B1 | any | 12 | 8% | 42% | 71% |
| accuracy | opus:B1 | majority | 12 | 8% | 33% | 71% |
| accuracy | opus:B1 | sample | 36 | 8% | 33% | 71% |
| accuracy | opus:B2 | any | 12 | 8% | 33% | 71% |
| accuracy | opus:B2 | majority | 12 | 8% | 33% | 71% |
| accuracy | opus:B2 | sample | 36 | 8% | 31% | 71% |
| accuracy | opus:B3 | any | 12 | 8% | 17% | 71% |
| accuracy | opus:B3 | majority | 12 | 8% | 17% | 71% |
| accuracy | opus:B3 | sample | 36 | 8% | 17% | 71% |

## Timed sessions

| condition | n | capped | median time | correct |
|---|---|---|---|---|
| manual | 24 | 1 | 1.44 min | 100% (24) |

Times are censored at the 10-minute cap; a capped session counts as 10 minutes. Correctness is against the blind label window where a label exists.
