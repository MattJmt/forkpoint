# Checks from the review of the blog post (post hoc, exploratory)

Held-out accuracy pairs. Forkpoint is deterministic, models use their first sample.

## 1. Causal file, pairs whose patches differ in more than one file

7 pairs have a causal file. Differing files per pair: a4-t10-w2_deep100 1, a4-t11-s1_nothink 1, a4-t14-t2_nothink80_d29 2, a4-t20-s3_nothink24_rep 1, a4-t4-r1_thinkretry 3, a4-t7-w2_deep100 1, a4-t9-r2_lb8 7.

| method | multi-file pairs | file in top 3 | file in top 1 |
|---|---|---|---|
| Forkpoint (alignment) | 3 | 2 | 2 |
| Forkpoint (line diff) | 3 | 1 | 0 |
| Opus 5.5, failing run only | 3 | 2 | 2 |
| Opus 5.5, both runs | 3 | 2 | 2 |
| Opus 5.5, windows | 3 | 2 | 2 |
| Fable 5.2, both runs | 3 | 2 | 2 |
| Fable 5.2, windows | 3 | 2 | 2 |
| Haiku 5.5, both runs | 3 | 2 | 2 |
| Haiku 5.5, windows | 3 | 2 | 2 |
| trivial: list the differing files | 3 | 2.43 expected (at least 2) | 0.98 expected |

## 2. Labelled step: top 1 and top 3

| method | top 1 | top 3 |
|---|---|---|
| Forkpoint (alignment) | 1/12 | 4/12 |
| Forkpoint (line diff) | 0/12 | 4/12 |
| Opus 5.5, failing run only | 1/12 | 3/12 |
| Opus 5.5, both runs | 1/12 | 3/12 |
| Opus 5.5, windows | 1/12 | 2/12 |
| Fable 5.2, both runs | 1/12 | 3/12 |
| Fable 5.2, windows | 1/12 | 3/12 |
| Haiku 5.5, both runs | 1/12 | 2/12 |
| Haiku 5.5, windows | 2/12 | 3/12 |

## 3. Cost of the windows, split

Median cost per pair: Opus both runs $1.3017, Opus windows $0.1421, Haiku windows $0.0031.
Shorter prompt, same model (Opus both runs / Opus windows): 9.2x.
Cheaper model, same input (Opus windows / Haiku windows): 45.8x.

## 4. Prompt size, both runs / windows

| model | median per-pair ratio of input tokens | range |
|---|---|---|
| opus | 9.3 | 2.9 to 22.5 |
| fable | 8.6 | 2.9 to 11.2 |
| haiku | 8.7 | 2.9 to 20.6 |
