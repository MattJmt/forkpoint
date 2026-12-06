# Scores: suite a4

Run 2026-12-05T20:59:43-05:00 on commit 13ce65c; fitted configuration from results/fit/config.json; primary aggregation over model samples: `first` (secondary: majority of 3, any of 3). 12 pair(s) scored: accuracy: 12.

## Missing or partial inputs

- labels: 0 of 12 pairs have a blind label; step accuracy is blank for the rest
- model baselines: 0 of 12 pairs have results under /home/mj-seas/forkpoint/results/baseline
- transplant: 0 of 12 pairs have graded results under /home/mj-seas/forkpoint/results/transplant

## Headline (accuracy pairs; Wilson 95% intervals)

| method | n | top-1 | top-3 | top-3 95% CI | file top-1 | file top-3 | median cost (USD) | median input tokens | unparsed |
|---|---|---|---|---|---|---|---|---|---|
| forkpoint | 12 |  |  | - |  (0) |  (0) | 0.0 | 0 | 0 |
| forkpoint:priors | 12 |  |  | - |  (0) |  (0) | 0.0 | 0 | 0 |
| forkpoint:rule-earliest | 12 |  |  | - |  (0) |  (0) | 0.0 | 0 | 0 |
| forkpoint:rule-sum | 12 |  |  | - |  (0) |  (0) | 0.0 | 0 | 0 |
| forkpoint:strict | 12 |  |  | - |  (0) |  (0) | 0.0 | 0 | 0 |
| forkpoint:textdiff | 12 |  |  | - |  (0) |  (0) | 0.0 | 0 | 0 |
| forkpoint:without-actions | 12 |  |  | - |  (0) |  (0) | 0.0 | 0 | 0 |
| forkpoint:without-file_state | 12 |  |  | - |  (0) |  (0) | 0.0 | 0 | 0 |
| forkpoint:without-outcomes | 12 |  |  | - |  (0) |  (0) | 0.0 | 0 | 0 |
| forkpoint:without-phase | 12 |  |  | - |  (0) |  (0) | 0.0 | 0 | 0 |

Blank cells: no label (step accuracy) or no causal file from the transplant check (file accuracy) for those pairs. `n` in parentheses is the number of pairs the file-level rate is computed on.

## Timed sessions

No timed session recorded for this suite.
