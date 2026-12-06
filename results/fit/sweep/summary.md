# Fit sweep: how many parameters may move

Commit 9b4b5c5+dirty; labels `data/labels.csv` (7 failing runs, 17 pairs). In-sample rates are on all pairs; CV is leave-one-failing-run-out (7 folds), each fold refitted under the same cap. Intervals are Wilson 95%.

| max moves | unit | in-sample top-3 | in-sample top-1 | CV top-3 (95% CI) | CV top-1 (95% CI) | moved | fitted values |
|---|---|---|---|---|---|---|---|
| 1 | pair | 18% (3/17) | 12% (2/17) | 18% (3/17; 6%-41%) | 0% (0/17; 0%-18%) | 1 | k=7 |
| 2 | pair | 35% (6/17) | 6% (1/17) | 18% (3/17; 6%-41%) | 0% (0/17; 0%-18%) | 2 | patch_bonus=0.0, edit_pass_only=0.0 |
| 3 | pair | 53% (9/17) | 18% (3/17) | 35% (6/17; 17%-59%) | 12% (2/17; 3%-34%) | 3 | patch_bonus=0.0, edit_pass_only=4.5, outcome_worse=0.0 |
| 4 | pair | 53% (9/17) | 29% (5/17) | 12% (2/17; 3%-34%) | 0% (0/17; 0%-18%) | 4 | patch_bonus=0.0, edit_pass_only=4.5, outcome_worse=0.0, reexplore=5.0 |
| unlimited | pair | 65% (11/17) | 47% (8/17) | 6% (1/17; 1%-27%) | 0% (0/17; 0%-18%) | 7 | k=4, patch_bonus=0.0, edit_pass_only=2.5, edit_differs=0.0, outcome_worse=0.0, unmatched_first=0.0, budget=3.0 |
| 1 | run | 17% (3/17) | 10% (2/17) | 18% (3/17; 6%-41%) | 0% (0/17; 0%-18%) | 1 | k=7 |
| 2 | run | 35% (6/17) | 7% (1/17) | 18% (3/17; 6%-41%) | 0% (0/17; 0%-18%) | 2 | patch_bonus=0.0, edit_pass_only=0.0 |
| 3 | run | 49% (9/17) | 17% (3/17) | 35% (6/17; 17%-59%) | 12% (2/17; 3%-34%) | 3 | patch_bonus=0.0, edit_pass_only=4.5, outcome_worse=0.0 |
| 4 | run | 49% (8/17) | 31% (5/17) | 12% (2/17; 3%-34%) | 0% (0/17; 0%-18%) | 4 | patch_bonus=0.0, edit_pass_only=4.5, edit_fail_only=5.0, outcome_worse=0.0 |
| unlimited | run | 61% (11/17) | 49% (9/17) | 0% (0/17; 0%-18%) | 0% (0/17; 0%-18%) | 8 | k=4, patch_bonus=0.0, edit_pass_only=2.5, edit_differs=0.0, outcome_worse=0.0, unmatched_first=0.0, reexplore=3.0, budget=3.5 |

`unit = run` averages the hit rate over the pairs of each failing run before averaging over runs, so a failing run with many passing partners does not dominate; the in-sample columns then show that per-run average, while the CV columns count pairs. Each row's full report is in its folder (`folder` column of summary.csv).
