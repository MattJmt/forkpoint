# Forkpoint

Forkpoint finds where a failing coding-agent run went wrong by aligning it step by step with a
passing run of the same task. It is the CS2680 final project (product track; course extension
of Assignments 2 and 3). The proposal is [docs/proposal.pdf](docs/proposal.pdf); the evaluation
rules, with every change since the proposal, are in [docs/protocol.md](docs/protocol.md).

**Status (2026-12-06):** tool built and frozen (git tag `frozen`, commit 13ce65c) before any
held-out result; development and held-out sessions, model baselines and transplant checks run
or running; results are written under `results/` as they are scored. Every number in the blog
post and poster comes from a file under `data/` or `results/`.

## Requirements

- `forkpoint/` itself: Python 3.10 or newer, standard library only.
- `scripts/baseline.py` and `scripts/figures.py`: a virtualenv at `.venv/` with
  `scripts/requirements.txt` (`anthropic`, `matplotlib`). The model baselines ran through the
  Claude Code CLI (`claude -p`) rather than the API; see the protocol's change log.
- `forkpoint transplant --grade`: Docker and the local SWE-bench Pro task images and offline
  grader from the course assignments (`evaluation_scripts/evaluate_one.sh`).
- `scripts/build_poster.py`: headless Google Chrome.

## Data

`data/runs/` holds harness runs imported with `scripts/import_runs.py`:

| Suite | Source | Runs | Tasks | Role |
|---|---|---|---|---|
| a3 | Assignment 3 local runs (SWE-bench Pro, course API standard and expert models) | 5 | 5 | development: 17 pairs, 7 failing runs |
| a4 | Assignment 4 local runs (SWE-bench Pro, self-hosted Qwen3.6-35B-A3B) | 15 | 25 | held-out: seeded draw of 12 accuracy pairs and 12 pilot pairs (`data/heldout_draw.csv`) |

Each run folder holds `run.json` (task to instance, final outcome, every attempt's grading),
`trace_<task>.jsonl.gz` (the harness trace) and `patch_<task>.diff` (the final patch).
`data/tasks.json` holds the public task statements. The source runs live in my private course
repository; to rebuild `data/runs/` from it:

```
python3 scripts/import_runs.py --suite a3 --src <COMPSCI-2680>/assignment3/starter_code/local_runs
python3 scripts/import_runs.py --suite a4 --src <COMPSCI-2680>/assignment4/runs
python3 scripts/import_tasks.py --src <COMPSCI-2680>/assignment4/starter_code
```

Measurements: `data/sessions.csv` (every timed diagnosis), `data/labels.csv` (development
labels), `data/labels_heldout.csv` (held-out labels), `data/pilot_assignment.csv` (timing-pilot
conditions). These files are written only by the tool, never by hand.

## Commands

```
python3 -m forkpoint pairs                  # development pairs (--suite a4 --list for held-out)
python3 -m forkpoint plan                   # the 7 development sessions and their progress
python3 -m forkpoint session [PAIR]         # timed by-hand diagnosis, then the label
python3 -m forkpoint show a3-t4-run1_v1 --step 12
python3 -m forkpoint diff PAIR [--html out.html]   # top 3 steps with the frozen weights; side-by-side view
python3 -m forkpoint draw --seed 2680       # the held-out draw (refuses to overwrite)
python3 -m forkpoint transplant PAIR --grade --controls   # which differing file is causal
python3 -m forkpoint fit                    # fit the ranking weights on the development labels
python3 -m forkpoint score --suite a4       # score Forkpoint, ablations and models
python3 -m forkpoint relabel PAIR           # append a post-hoc label (original row kept)
python3 -m forkpoint pilot                  # next timing-pilot session with its condition's aid
.venv/bin/python scripts/baseline.py PAIR --mode headless   # model baselines (see --help)
.venv/bin/python scripts/figures.py         # figures from results/
.venv/bin/python scripts/build_poster.py    # poster/poster.pdf from results/
bash scripts/reproduce.sh                   # tests, draw, fit, score, figures, environment record
python3 -m unittest discover tests
```

Blinding guards, from the protocol: `diff`, `score`, `transplant --grade` and the baseline
runner refuse a development pair until all 7 development sessions are recorded, and a held-out
pair until the `frozen` tag exists; `pilot` refuses until every held-out accuracy pair has a
blind label. `FORKPOINT_UNBLIND=1` overrides them for automated runs whose output is not read.

## Results layout

| Path | Contents |
|---|---|
| `results/fit/` | fitted configuration (`config.json`, frozen), fit report, cross-validation, parameter sweep |
| `results/score/<suite>/` | per-pair and summary tables, timing, scored sessions |
| `results/baseline/<pair>/` | one JSON per model call: prompt hash, tokens, cost, raw answer, parsed answer; `calls.csv` is the index, `failed_attempts/` the refused calls, `logs/` the run logs |
| `results/transplant/<pair>/` | transplanted patches, grader logs, `results.json` |
| `results/figures/` | figures (PNG and PDF), grayscale-safe |
| `results/examples/` | the `forkpoint diff` answer shown on the poster |
| `results/exploratory/` | post-hoc analyses written after the held-out score, labelled as such (`scripts/exploratory_budget.py`) |
| `results/superseded/` | model answers, transplants and the pre-label score for the two held-out pairs replaced by the redraw (not scored) |
| `results/environment.txt` | hardware, OS, Python, Docker and package versions of the run |

## Reproducing

`bash scripts/reproduce.sh` rebuilds every table and figure from the CSVs and JSON records in
`data/` and `results/`. It does not call models or the grader unless `--with-models` or
`--with-grading` is passed; those need the Claude Code CLI with a signed-in account and the
task images respectively.
