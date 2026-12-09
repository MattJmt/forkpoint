# Forkpoint

Forkpoint finds where a failing coding-agent run went wrong by lining it up, step by step, with a
passing run of the same task. It names the three steps of the failing run most likely to be where it
went off track, each with a one-line reason. It is plain Python with no dependencies and makes no
model calls.

![Two agent runs drawn as the strands of a DNA helix. Shared actions join the strands until the fork point, where the passing and the failing run separate. Below, two DNA sequences and two agent runs are aligned the same way.](results/figures/blog/cover.webp)

This was my CS2680 (Harvard, Fall 2026) final project. The write-up is the
[course blog post](https://github.com/HarvardMadSys/cs2680-blog/pull/134), the poster is
[poster/poster.pdf](poster/poster.pdf), the proposal is [docs/proposal.pdf](docs/proposal.pdf), and the
evaluation rules, with every change made to them, are in [docs/protocol.md](docs/protocol.md).

## How it works

Each tool call is reduced to a signature: tool, target, category and outcome, so
`go test ./lib/benchmark` becomes a test command on that package that passed or failed. The two runs
then become two sequences, which Forkpoint aligns with Needleman-Wunsch, the algorithm biologists use
to align DNA and protein sequences (+3 for the same action on the same target, +1 for the same kind of
action on overlapping targets, -1 for a mismatch or a gap). Four groups of signals propose candidate
steps:

- **file state:** edits to files where the two final patches differ
- **outcomes:** the same action with a different result
- **actions:** stretches of the failing run with no counterpart
- **phase:** running out of turns or time, and exploring again after a hand-off

The weights were fitted on 17 development pairs and then frozen (git tag `frozen`, commit 13ce65c)
before any held-out result was computed.

![How Forkpoint works: two runs are aligned step by step, the divergences are scored, and the top 3 steps are reported.](results/figures/blog/how_it_works.webp)

## Results in short

Tested on 12 held-out pairs from a different model (a self-hosted Qwen3.6-35B-A3B), one pair per task,
against my own blind labels and a file-swap test that the hidden tests decide.

- **Labelled step in the top 3:** Forkpoint 4 of 12 (33%), Claude Opus 5.5 with both runs 3 of 12 (25%).
  Forkpoint costs nothing to run and Opus about $1.30 per pair. All 95% intervals overlap, and a plain
  line diff in place of the alignment also gets 4 of 12.
- **File that caused the failure in the top 3** (7 pairs where swapping one file fixes the run):
  Forkpoint, Opus and Fable 5.2 all get 5 of 7, the line diff 4, Haiku 5.5 on Forkpoint's windows 6.
  In 4 of the 7 pairs only one file differs, and on the other 3 just listing the differing files would
  get at least 2 of 3, the same as Forkpoint and every Claude model.
- **Forkpoint's windows** (only the stretches where the runs diverge) make the prompt about nine times
  smaller. Haiku on the windows found as many steps as Opus on both full traces, for $0.003 instead of
  $1.30 per pair.
- **Always answering "the last three steps"** gets 7 of 12 (58%), more than any method, and 13 of 24 on
  all fresh pairs. It was added after seeing the labels. Many runs ran out of budget, and the labelling
  rules put that failure at the last step, which favors late guesses.
- **By hand was already fast:** a median of 1.8 minutes per held-out pair. In a 12-session timing pilot
  the medians were 63 s by hand, 59 s with Opus's answer and 75 s with Forkpoint's output.
- **The labels are a rough target.** On the 7 file-swap pairs, Forkpoint missed my label 4 times but
  still named the causal file in 3 of them, and Opus missed it 5 times and named the file in all 5
  (post hoc, `results/exploratory/label_vs_file.md`). Further checks are in
  `results/exploratory/review_checks.md`.
- **A rule change made after the results** raised the score from 33% to 58% on the same pairs, but got
  3 of 12 on 12 new pairs, the same as the frozen version. All numbers above are for the frozen version.

![Bar chart: share of the 12 held-out pairs with the labelled step in the top 3, with 95% intervals and cost per pair, for Forkpoint, the line diff and the Claude models.](results/figures/blog/top3_by_method.svg)

![Bar chart: share of the 7 file-swap pairs with the causal file in the top 3, with 95% intervals, for the same methods.](results/figures/blog/file_top3.svg)

The numbers come from [results/score/a4/summary.md](results/score/a4/summary.md),
[results/followup/pooled.md](results/followup/pooled.md), [results/pilot/summary.md](results/pilot/summary.md)
and [results/exploratory/](results/exploratory/).

## Quick start

Python 3.10 or newer, nothing to install:

```bash
git clone https://github.com/MattJmt/forkpoint.git && cd forkpoint
python3 -m forkpoint diff a4-t4-r1_thinkretry-vs-s2_nothink16 --html out.html
```

This prints the top 3 steps and writes the side-by-side view below to `out.html`. Clone the repository
rather than downloading a zip: `diff` checks for the `frozen` git tag before it shows a held-out pair.

![Side-by-side view of a passing and a failing run, with step 24 of the failing run marked as candidate 1.](results/figures/blog/example_output.webp)

Other things to try:

```bash
# every held-out pair
python3 -m forkpoint pairs --suite a4 --list
# one step of the failing run in full
python3 -m forkpoint show a4-t4-s2_nothink16 --step 24
# the line-diff ablation, and one signal group switched off
python3 -m forkpoint diff a4-t4-r1_thinkretry-vs-s2_nothink16 --method textdiff
python3 -m forkpoint diff a4-t4-r1_thinkretry-vs-s2_nothink16 --without file_state
# the test suite
python3 -m unittest discover tests
```

## Reproduce the results

Every table and figure can be rebuilt from the recorded data in `data/` and `results/`:

```bash
python3 -m venv .venv
.venv/bin/pip install -r scripts/requirements.txt    # matplotlib, pillow, anthropic
bash scripts/reproduce.sh
```

It runs the tests, refits the weights and checks that they match the frozen ones, scores every method,
and redraws the figures. It makes no model calls and needs no GPU or network. Without `.venv` it still
scores everything and skips the figures. The two schematic images (`cover.webp`, `how_it_works.webp`)
also need headless Google Chrome and are skipped without it.

## Replicate on other hardware

The recorded run was on Ubuntu 24.04 with an Intel Core Ultra 9 185H, 62 GB of RAM, Python 3.13.5 and
Docker 29.1. `results/environment.txt` has the full list, and `reproduce.sh` rewrites it for your
machine. Nothing in Forkpoint depends on that machine:

| What | Needs | Same numbers as recorded? |
|---|---|---|
| Forkpoint on a pair | Python 3.10+, standard library only (tested on Linux with 3.13) | Yes, it is deterministic |
| All tables and figures from the recorded data | bash, plus `.venv` for the figures | Yes, except run timestamps and runtime columns |
| Model baselines (`--with-models`) | an Anthropic API key, or a signed-in Claude Code CLI | Close, not exact, because the models are sampled |
| File-swap test (`--with-grading`) | Docker, the SWE-bench Pro task images and a grader script | Yes, if the task's tests are deterministic |
| The agent runs themselves | the course's agent harness and model servers | Not from this repository, the traces are the recorded input |

On Windows, run `reproduce.sh` from WSL or Git Bash, and use `python` if `python3` is not found.

**Model baselines.** `bash scripts/reproduce.sh --with-models` reruns the Claude baselines on the 12
held-out pairs through the API with `ANTHROPIC_API_KEY` set. The recorded results were made with
`--mode headless`, which runs the same prompts through a signed-in Claude Code CLI (`claude -p`). See
`.venv/bin/python scripts/baseline.py --help`. All conditions would cost about $258 at list price.

**File-swap test.** `forkpoint transplant PAIR --grade --controls` puts each differing file of the passing
patch into the failing patch and grades the result. It calls
`$FORKPOINT_COURSE_DIR/assignment4/starter_code/evaluation_scripts/evaluate_one.sh TASK PATCH OUT_DIR`
(`assignment3` for the development pairs), which must print `1` (tests pass) or `0` on its last line.
That script came with the course and is not included here. Any script with the same interface works,
for example a wrapper around the official SWE-bench Pro evaluation.

## Use it on your own agent runs

Forkpoint reads runs from `data/runs/<suite>/<run>/`. To add your own, make one folder per run:

```
data/runs/mine/good/run.json            the run's outcome on each task (below)
data/runs/mine/good/trace_1.jsonl.gz    the trace of task 1, gzipped JSON lines
data/runs/mine/good/patch_1.diff        the final patch (optional, for the file-state signals)
data/runs/mine/bad/...                  the same for a run that failed
```

`run.json` needs only the suite, the run name, and each task's instance and outcome:

```json
{"suite": "mine", "run": "good",
 "tasks": {"1": {"instance": "my-task", "outcome": "PASS"}}}
```

Then run `python3 -m forkpoint diff mine-t1-good-vs-bad --html out.html`. A pair id is
`<suite>-t<task>-<passing run>-vs-<failing run>`.

Each line of a trace is one event. Only two kinds are required:

```json
{"event": "tool_call", "tool_name": "bash", "arguments": {"command": "go test ./..."}}
{"event": "tool_result", "tool_name": "bash", "result": "FAIL ...", "is_error": false}
```

Optional events are `{"event": "run_end", "reason": "max_iterations"}`, which the budget signal uses
(`time_limit` and `run_time_limit` also count), and `{"event": "api_request", "model_id": ...}`.
The tool names Forkpoint understands are `bash` (shell commands are classified into tests, builds, git,
file writes and reads), `read_file`, `write_file`, `edit_file`, `search` and `done`. Others are kept
as generic actions. If your agent uses different names, map them when you convert its logs. The
frozen weights were fitted on traces from one harness, so treat them as a starting point, and refit on
your own labels with `forkpoint fit` if you have some.

## Requirements

- `forkpoint/` itself: Python 3.10 or newer, standard library only.
- `scripts/baseline.py`, `scripts/figures.py` and `scripts/blog_figures.py`: a virtualenv at `.venv/` with
  `scripts/requirements.txt` (`anthropic`, `matplotlib`, `pillow`).
- `forkpoint transplant --grade`: Docker, the SWE-bench Pro task images and a grader script (see above).
- `scripts/build_poster.py` and the two schematic blog images: headless Google Chrome, and `pdftoppm`
  (poppler-utils) for the poster preview.

## Data

`data/runs/` holds the harness runs imported with `scripts/import_runs.py`:

| Suite | Source | Runs | Tasks | Role |
|---|---|---|---|---|
| a3 | Assignment 3 local runs (SWE-bench Pro, course API standard and expert models) | 5 | 5 | development: 17 pairs, 7 failing runs |
| a4 | Assignment 4 local runs (SWE-bench Pro, self-hosted Qwen3.6-35B-A3B) | 15 | 25 | held-out: seeded draw of 12 accuracy pairs and 12 pilot pairs (`data/heldout_draw.csv`) |

Each run folder holds `run.json` (task to instance, final outcome, every attempt's grading),
`trace_<task>.jsonl.gz` (the harness trace) and `patch_<task>.diff` (the final patch). The traces log
tool calls and results only, not the model's text. `data/tasks.json` holds the public task statements.
The source runs live in a private course repository. To rebuild `data/runs/` from a copy of it:

```
python3 scripts/import_runs.py --suite a3 --src <course repo>/assignment3/starter_code/local_runs
python3 scripts/import_runs.py --suite a4 --src <course repo>/assignment4/runs
python3 scripts/import_tasks.py --src <course repo>/assignment4/starter_code
```

Measurements: `data/sessions.csv` (every timed diagnosis), `data/labels.csv` (development
labels), `data/labels_heldout.csv` (held-out labels), `data/pilot_assignment.csv` (timing-pilot
conditions), `data/followup_draw.csv` (the 21 follow-up pairs, 12 of them labelled). Sessions and
labels are written only by the tool, never by hand. Files ending in `_v1` or `_v2` are earlier
draws, replaced for reasons given in the protocol's change log.

## Commands

```
python3 -m forkpoint pairs                  # development pairs (--suite a4 --list for held-out)
python3 -m forkpoint plan                   # the 7 development sessions and their progress
python3 -m forkpoint session [PAIR]         # timed by-hand diagnosis, then the label
python3 -m forkpoint show a3-t4-run1_v1 --step 12
python3 -m forkpoint diff PAIR [--html out.html]   # top 3 steps, and the side-by-side view
python3 -m forkpoint draw --seed 2680       # the held-out draw (refuses to overwrite)
python3 -m forkpoint transplant PAIR --grade --controls   # which differing file is causal
python3 -m forkpoint fit                    # fit the ranking weights on the development labels
python3 -m forkpoint score --suite a4       # score Forkpoint, ablations and models
python3 -m forkpoint relabel PAIR           # append a post-hoc label (original row kept)
python3 -m forkpoint pilot                  # next timing-pilot session with its condition's aid
.venv/bin/python scripts/baseline.py PAIR --mode headless   # model baselines (see --help)
.venv/bin/python scripts/figures.py         # figures from results/
.venv/bin/python scripts/blog_figures.py    # the blog post's figures (SVG, WebP)
python3 scripts/score_followup.py           # the 12 follow-up pairs, then scripts/pool_followup.py
python3 scripts/score_pilot.py              # time per condition in the timing pilot
python3 scripts/exploratory_labels.py       # labelled step vs causal file (post hoc)
python3 scripts/exploratory_review.py       # checks asked for in the review of the blog post (post hoc)
.venv/bin/python scripts/build_poster.py    # poster/poster.pdf from results/
bash scripts/reproduce.sh                   # tests, draw, fit, score, figures, environment record
python3 -m unittest discover tests
```

Blinding guards from the protocol: `diff`, `score`, `transplant --grade` and the baseline runner
refuse a development pair until all 7 development sessions are recorded, and a held-out pair until
the `frozen` tag exists. `pilot` refuses until every held-out accuracy pair has a blind label.
`FORKPOINT_UNBLIND=1` overrides them for automated runs whose output is not read.

## Results layout

| Path | Contents |
|---|---|
| `results/fit/` | fitted configuration (`config.json`, frozen), fit report, cross-validation, parameter sweep |
| `results/score/<suite>/` | per-pair and summary tables, timing, scored sessions |
| `results/baseline/<pair>/` | one JSON per model call: prompt hash, tokens, cost, raw answer, parsed answer. `calls.csv` is the index, `failed_attempts/` the refused calls, `logs/` the run logs |
| `results/transplant/<pair>/` | transplanted patches, grader logs, `results.json` |
| `results/figures/` | figures (PNG and PDF), grayscale-safe |
| `results/figures/blog/` | the blog post's figures and the label positions behind them |
| `results/followup/` | the 12 follow-up pairs, and all 24 fresh pairs pooled with the "last three steps" guess (`scripts/draw_followup.py`, `score_followup.py`, `pool_followup.py`) |
| `results/pilot/` | timing pilot: minutes per session and per condition |
| `results/exploratory/` | post-hoc analyses written after the held-out score, labelled as such (`scripts/exploratory_budget.py`, `scripts/exploratory_labels.py`, `scripts/exploratory_review.py`) |
| `results/examples/` | the `forkpoint diff` answer shown on the poster |
| `results/superseded/` | model answers, transplants and the pre-label score for the two held-out pairs replaced by the redraw (not scored) |
| `results/ai_use.csv` | Claude Code requests and output tokens used to build the project |
| `results/environment.txt` | hardware, OS, Python, Docker and package versions of the run |

## License

The code is under the MIT License (see [LICENSE](LICENSE)). The recorded runs in `data/runs/` and the
grader logs in `results/transplant/` contain excerpts of the open-source projects in SWE-bench Pro,
which stay under their own licenses, and `data/tasks.json` holds task statements from SWE-bench Pro.
