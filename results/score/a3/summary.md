# Scores: suite a3

Run 2026-12-06T00:47:07-05:00 on commit 13ce65c+dirty; fitted configuration from /home/mj-seas/forkpoint/results/fit/config.json; primary aggregation over model samples: `first` (secondary: majority of 3, any of 3). 17 pair(s) scored: accuracy: 17.

## Headline (accuracy pairs; Wilson 95% intervals)

| method | n | top-1 | top-3 | top-3 95% CI | file top-1 | file top-3 | median cost (USD) | median input tokens | unparsed |
|---|---|---|---|---|---|---|---|---|---|
| fable:B2 | 17 | 0% | 0% | 0%-18% | 73% (11) | 82% (11) | 2.2299 | 241733 | 0 |
| fable:B3 | 17 | 0% | 12% | 3%-34% | 64% (11) | 82% (11) | 0.4138 | 30201 | 0 |
| forkpoint | 17 | 18% | 53% | 31%-74% | 0% (11) | 55% (11) | 0.0 | 0 | 0 |
| forkpoint:priors | 17 | 6% | 12% | 3%-34% | 45% (11) | 73% (11) | 0.0 | 0 | 0 |
| forkpoint:rule-earliest | 17 | 0% | 12% | 3%-34% | 64% (11) | 64% (11) | 0.0 | 0 | 0 |
| forkpoint:rule-sum | 17 | 18% | 53% | 31%-74% | 0% (11) | 55% (11) | 0.0 | 0 | 0 |
| forkpoint:strict | 17 | 18% | 41% | 22%-64% | 0% (11) | 36% (11) | 0.0 | 0 | 0 |
| forkpoint:textdiff | 17 | 6% | 41% | 22%-64% | 9% (11) | 73% (11) | 0.0 | 0 | 0 |
| forkpoint:without-actions | 17 | 6% | 41% | 22%-64% | 27% (11) | 64% (11) | 0.0 | 0 | 0 |
| forkpoint:without-file_state | 17 | 24% | 47% | 26%-69% | 0% (11) | 27% (11) | 0.0 | 0 | 0 |
| forkpoint:without-outcomes | 17 | 18% | 53% | 31%-74% | 0% (11) | 55% (11) | 0.0 | 0 | 0 |
| forkpoint:without-phase | 17 | 18% | 18% | 6%-41% | 9% (11) | 64% (11) | 0.0 | 0 | 0 |
| haiku:B2 | 17 | 0% | 12% | 3%-34% | 64% (11) | 73% (11) | 0.1976 | 369033 | 0 |
| haiku:B3 | 17 | 0% | 12% | 3%-34% | 55% (11) | 64% (11) | 0.0058 | 30516 | 0 |
| opus:B1 | 17 | 0% | 24% | 10%-47% | 64% (11) | 91% (11) | 1.1122 | 268786 | 0 |
| opus:B2 | 17 | 0% | 18% | 6%-41% | 73% (11) | 73% (11) | 2.0084 | 484536 | 0 |
| opus:B3 | 17 | 0% | 12% | 3%-34% | 73% (11) | 82% (11) | 0.2381 | 53364 | 0 |

Blank cells: no label (step accuracy) or no causal file from the transplant check (file accuracy) for those pairs. `n` in parentheses is the number of pairs the file-level rate is computed on.

## Secondary rows

| role | method | aggregation | n | top-1 | top-3 | file top-3 |
|---|---|---|---|---|---|---|
| accuracy | fable:B2 | any | 17 | 0% | 0% | 82% |
| accuracy | fable:B2 | majority | 17 | 0% | 0% | 82% |
| accuracy | fable:B2 | sample | 17 | 0% | 0% | 82% |
| accuracy | fable:B3 | any | 17 | 0% | 12% | 82% |
| accuracy | fable:B3 | majority | 17 | 0% | 12% | 82% |
| accuracy | fable:B3 | sample | 17 | 0% | 12% | 82% |
| accuracy | haiku:B2 | any | 17 | 0% | 12% | 73% |
| accuracy | haiku:B2 | majority | 17 | 0% | 12% | 73% |
| accuracy | haiku:B2 | sample | 17 | 0% | 12% | 73% |
| accuracy | haiku:B3 | any | 17 | 0% | 12% | 64% |
| accuracy | haiku:B3 | majority | 17 | 0% | 12% | 64% |
| accuracy | haiku:B3 | sample | 17 | 0% | 12% | 64% |
| accuracy | opus:B1 | any | 17 | 0% | 24% | 91% |
| accuracy | opus:B1 | majority | 17 | 0% | 24% | 91% |
| accuracy | opus:B1 | sample | 17 | 0% | 24% | 91% |
| accuracy | opus:B2 | any | 17 | 0% | 18% | 73% |
| accuracy | opus:B2 | majority | 17 | 0% | 18% | 73% |
| accuracy | opus:B2 | sample | 17 | 0% | 18% | 73% |
| accuracy | opus:B3 | any | 17 | 0% | 12% | 82% |
| accuracy | opus:B3 | majority | 17 | 0% | 12% | 82% |
| accuracy | opus:B3 | sample | 17 | 0% | 12% | 82% |

## Timed sessions

| condition | n | capped | median time | correct |
|---|---|---|---|---|
| manual | 7 | 0 | 4.11 min | 86% (7) |

Times are censored at the 10-minute cap; a capped session counts as 10 minutes. Correctness is against the blind label window where a label exists.
