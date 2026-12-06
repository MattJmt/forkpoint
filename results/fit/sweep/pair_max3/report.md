# Fit on the development labels

Run 2026-12-05T20:44:48-05:00 on commit 9b4b5c5+dirty; labels from `data/labels.csv` (7 failing runs, 17 pairs); unit = pair; 3.8 s.

## Result

- Top-3 rate: priors 0.12 -> fitted 0.53 (9/17 pairs). Top-1: 0.06 -> 0.18.
- Parameters moved from the priors: 3 (k = 5, patch_bonus = 0.0); 4 sweep(s), 121 evaluations; at most 3 parameter(s) allowed to move.
- Leave-one-failing-run-out CV top-3 rate: 0.35 (6/17 pairs; Wilson 95% 0.17-0.59), top-1 0.12. The gap to the in-sample rate is the overfit.

## Weights

| kind | prior | fitted |
|---|---|---|
| edit_pass_only | 3.5 | 4.5 |
| edit_fail_only | 3.0 | 3.0 |
| edit_differs | 1.5 | 1.5 |
| outcome_worse | 2.5 | 0.0 |
| outcome_differs | 1.0 | 1.0 |
| unmatched_first | 2.0 | 2.0 |
| unmatched_later | 1.0 | 1.0 |
| reexplore | 2.5 | 2.5 |
| budget | 2.0 | 2.0 |

## Search trail

- sweep 1: k 5 -> 7 (top3 0.18, top1 0.12)
- sweep 1: patch_bonus 1.5 -> 0.0 (top3 0.29, top1 0.00)
- sweep 1: edit_pass_only 3.5 -> 0.0 (top3 0.29, top1 0.06)
- sweep 2: k 7 -> 5 (top3 0.35, top1 0.06)
- sweep 2: outcome_worse 2.5 -> 0.0 (top3 0.47, top1 0.24)
- sweep 3: edit_pass_only 0.0 -> 3.5 (top3 0.53, top1 0.12)
- sweep 3: edit_pass_only 3.5 -> 4.5 (top3 0.53, top1 0.18)

## Variants on the same labels

| variant | top-3 | top-1 | hits | mean label rank | ranked steps | changes |
|---|---|---|---|---|---|---|
| fitted | 0.53 | 0.18 | 9/17 | 3.25 | 9.0 | 3 |
| priors | 0.12 | 0.06 | 2/17 | 5.92 | 8.9 | 0 |
| fitted+proposal-strict | 0.41 | 0.18 | 7/17 | 3.08 | 10.9 | 5 |
| priors+proposal-strict | 0.35 | 0.12 | 6/17 | 4.42 | 10.9 | 2 |
| fitted textdiff | 0.41 | 0.06 | 7/17 | 3.42 | 7.3 | 3 |
| fitted without actions | 0.41 | 0.06 | 7/17 | 2.25 | 5.5 | 3 |
| fitted without outcomes | 0.53 | 0.18 | 9/17 | 3.25 | 7.5 | 3 |
| fitted without file_state | 0.47 | 0.24 | 8/17 | 2.4 | 7.3 | 3 |
| fitted without phase | 0.18 | 0.18 | 3/17 | 3.71 | 8.3 | 3 |
| fitted rule=sum | 0.53 | 0.18 | 9/17 | 3.33 | 9.0 | 3 |
| fitted rule=earliest | 0.12 | 0.00 | 2/17 | 6.92 | 9.0 | 3 |

## Per failing run (fitted configuration)

| failing run | cause | label window | pairs | top-3 hits | label ranks | CV top-3 hits |
|---|---|---|---|---|---|---|
| a3-t1-run2_v2 | incomplete fix | 67-71 | 2 | 1 | -;1 | 0 |
| a3-t1-run5_v3b_compacted_handoff | budget exhausted | 112-114 | 2 | 1 | 3;6 | 1 |
| a3-t2-run1_v1 | environment error | 41-45 | 3 | 2 | 1;1;- | 2 |
| a3-t3-run4_v3a_fresh_handoff_stopped | budget exhausted | 87-89 | 4 | 3 | 3;2;-;3 | 3 |
| a3-t4-run1_v1 | incomplete fix | 107-111 | 2 | 2 | 2;2 | 0 |
| a3-t4-run4_v3a_fresh_handoff_stopped | wrong localization | 64-68 | 2 | 0 | 7;- | 0 |
| a3-t4-run5_v3b_compacted_handoff | environment error | 86-90 | 2 | 0 | 8;- | 0 |

Grids: weights 0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0; k 2, 3, 4, 5, 7, 10; patch_bonus 0.0, 1.0, 1.5, 2.0, 3.0. Objective: top-3 rate, then top-1 rate, then fewest parameters moved from the priors.
