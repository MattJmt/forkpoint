# Fit on the development labels

Run 2026-12-05T20:45:08-05:00 on commit 9b4b5c5+dirty; labels from `data/labels.csv` (7 failing runs, 17 pairs); unit = run; 4.7 s.

## Result

- Top-3 rate: priors 0.12 -> fitted 0.49 (8/17 pairs). Top-1: 0.05 -> 0.31.
- Parameters moved from the priors: 4 (k = 5, patch_bonus = 0.0); 3 sweep(s), 127 evaluations; at most 4 parameter(s) allowed to move.
- Leave-one-failing-run-out CV top-3 rate: 0.12 (2/17 pairs; Wilson 95% 0.03-0.34), top-1 0.00. The gap to the in-sample rate is the overfit.

## Weights

| kind | prior | fitted |
|---|---|---|
| edit_pass_only | 3.5 | 4.5 |
| edit_fail_only | 3.0 | 5.0 |
| edit_differs | 1.5 | 1.5 |
| outcome_worse | 2.5 | 0.0 |
| outcome_differs | 1.0 | 1.0 |
| unmatched_first | 2.0 | 2.0 |
| unmatched_later | 1.0 | 1.0 |
| reexplore | 2.5 | 2.5 |
| budget | 2.0 | 2.0 |

## Search trail

- sweep 1: k 5 -> 7 (top3 0.17, top1 0.10)
- sweep 1: patch_bonus 1.5 -> 0.0 (top3 0.31, top1 0.00)
- sweep 1: edit_pass_only 3.5 -> 0.0 (top3 0.31, top1 0.07)
- sweep 1: outcome_worse 2.5 -> 0.0 (top3 0.42, top1 0.24)
- sweep 2: k 7 -> 5 (top3 0.42, top1 0.24)
- sweep 2: edit_pass_only 0.0 -> 3.5 (top3 0.49, top1 0.10)
- sweep 2: edit_pass_only 3.5 -> 4.5 (top3 0.49, top1 0.17)
- sweep 2: edit_fail_only 3.0 -> 5.0 (top3 0.49, top1 0.31)

## Variants on the same labels

| variant | top-3 | top-1 | hits | mean label rank | ranked steps | changes |
|---|---|---|---|---|---|---|
| fitted | 0.49 | 0.31 | 8/17 | 2.92 | 9.0 | 4 |
| priors | 0.12 | 0.05 | 2/17 | 5.92 | 8.9 | 0 |
| fitted+proposal-strict | 0.45 | 0.31 | 7/17 | 2.83 | 10.9 | 6 |
| priors+proposal-strict | 0.38 | 0.12 | 6/17 | 4.42 | 10.9 | 2 |
| fitted textdiff | 0.36 | 0.21 | 5/17 | 3.17 | 7.3 | 4 |
| fitted without actions | 0.46 | 0.21 | 8/17 | 2.0 | 5.5 | 4 |
| fitted without outcomes | 0.49 | 0.31 | 8/17 | 2.92 | 7.5 | 4 |
| fitted without file_state | 0.42 | 0.24 | 8/17 | 2.4 | 7.3 | 4 |
| fitted without phase | 0.31 | 0.31 | 5/17 | 2.43 | 8.3 | 4 |
| fitted rule=sum | 0.49 | 0.31 | 8/17 | 3.0 | 9.0 | 4 |
| fitted rule=earliest | 0.12 | 0.00 | 2/17 | 6.92 | 9.0 | 4 |

## Per failing run (fitted configuration)

| failing run | cause | label window | pairs | top-3 hits | label ranks | CV top-3 hits |
|---|---|---|---|---|---|---|
| a3-t1-run2_v2 | incomplete fix | 67-71 | 2 | 1 | -;1 | 0 |
| a3-t1-run5_v3b_compacted_handoff | budget exhausted | 112-114 | 2 | 2 | 1;1 | 1 |
| a3-t2-run1_v1 | environment error | 41-45 | 3 | 2 | 1;1;- | 0 |
| a3-t3-run4_v3a_fresh_handoff_stopped | budget exhausted | 87-89 | 4 | 1 | 4;3;-;4 | 1 |
| a3-t4-run1_v1 | incomplete fix | 107-111 | 2 | 2 | 2;2 | 0 |
| a3-t4-run4_v3a_fresh_handoff_stopped | wrong localization | 64-68 | 2 | 0 | 7;- | 0 |
| a3-t4-run5_v3b_compacted_handoff | environment error | 86-90 | 2 | 0 | 8;- | 0 |

Grids: weights 0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0; k 2, 3, 4, 5, 7, 10; patch_bonus 0.0, 1.0, 1.5, 2.0, 3.0. Objective: top-3 rate, then top-1 rate, then fewest parameters moved from the priors.
