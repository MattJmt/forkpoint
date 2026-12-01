# Forkpoint

Forkpoint finds where a failing coding-agent run went wrong by aligning it step by step with a
passing run of the same task. It is the CS2680 final project (product track; course extension
of Assignments 2 and 3). The proposal is [docs/proposal.pdf](docs/proposal.pdf).

**Status (2026-12-01):** the data import, pair listing, trace listing and timed-session tooling
are done. Step signatures, alignment, candidates and ranking are built, with weights that are
priors and not yet fitted. The fit on the development labels, the HTML view, the model baselines
and the patch-transplant check are not built yet. No result exists yet
(see [docs/protocol.md](docs/protocol.md)).

## Requirements

Python 3.10 or newer. Standard library only.

## Data

`data/runs/` holds harness runs imported with `scripts/import_runs.py`:

| Suite | Source | Runs | Tasks | Pass/fail pairs | Role |
|---|---|---|---|---|---|
| a3 | Assignment 3 local runs (SWE-bench Pro, course API standard and expert models) | 5 | 5 | 17 (7 failing runs) | development |
| a4 | Assignment 4 local runs (SWE-bench Pro, self-hosted Qwen3.6-35B-A3B) | 15 | 25 | 543 (110 failing runs, 20 tasks) | held-out |

Each run folder holds `run.json` (task to instance, final outcome, every attempt's grading),
`trace_<task>.jsonl.gz` (the harness trace) and `patch_<task>.diff` (the final patch).
The source runs live in my private course repository (COMPSCI-2680). To rebuild `data/runs/` from it:

```
python3 scripts/import_runs.py --suite a3 --src <COMPSCI-2680>/assignment3/starter_code/local_runs
python3 scripts/import_runs.py --suite a4 --src <COMPSCI-2680>/assignment4/runs
```

## Commands

```
python3 -m forkpoint pairs                  # development pairs
python3 -m forkpoint plan                   # the 7 timed manual sessions and their progress
python3 -m forkpoint session                # run the next planned session (timer + label)
python3 -m forkpoint show a3-t4-run1_v1     # numbered steps of one trace
python3 -m forkpoint show a3-t4-run1_v1 --step 12
python3 -m forkpoint diff <pair>            # top 3 steps where the failing run went wrong
python3 -m unittest discover tests          # tests
```

`diff` follows the protocol's blinding rules. It refuses a development pair until all 7 manual
sessions are recorded, and a held-out pair until the repository has a `frozen` tag. Setting
`FORKPOINT_UNBLIND=1` overrides this, for automated runs whose output is not read.
`diff --method textdiff`, `--without <groups>` and `--rule` are the ablations.

Measurements go to `data/sessions.csv` (timed diagnoses), `data/labels.csv` (development labels) and
`data/labels_heldout.csv` (held-out labels).
