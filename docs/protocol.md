# Evaluation protocol

This file fixes how pairs are diagnosed, timed, labelled and scored, before any results exist.
If the protocol changes, add an entry to the change log at the bottom and report it in the blog
post.

## Terms

- **Step.** The n-th tool call in a trace, together with its result. Step numbers are the ones in
  `python3 -m forkpoint show <trace>` and in `work/<pair>/fail.steps.txt`.
- **Pair.** A passing run and a failing run of the same task.
- **Decisive step.** The earliest step in the failing run after which the run does not recover,
  and which explains why its outcome differs from the passing run (proposal, Section 6).
- **Label.** The decisive step and one cause, recorded once per failing run. Pairs that share a
  failing run are scored against the same label. A step counts as correct if it falls inside the
  five-step window centred on the labelled step (step ± 2, clipped to the trace).
- **Blind label.** A label written in a manual session before any Forkpoint, model or trace-tool
  output for that failing run has been seen. Only blind labels are used to score accuracy.
- **Causes.** Pick the one that best explains the different outcome:

  | Cause | Use when |
  |---|---|
  | wrong localization | the run works on the wrong file, function or component |
  | incomplete fix | the right place, but part of the requirement is never implemented |
  | wrong fix | the right place, but the change is incorrect |
  | tests misread or not run | the run skips tests, misreads their output, or trusts a broken test command |
  | budget exhausted | iterations, time or tokens run out before the run finishes its work |
  | environment error | the sandbox, a tool or the API fails, and the failure decides the outcome |
  | hand-off failure | a change of model or a new attempt loses or repeats earlier progress |

## How to find the decisive step

The question for each failing run is: at which step did this run lose?

1. **What differs in the result.** Read the gradings, then compare the two final patches. The
   passing patch shows what a correct fix needed. Note what the failing patch lacks or does
   differently.
2. **Where that was decided.** In the failing run's step listing, find the steps that concern that
   difference: the edits, the test commands and their results, the hand-offs and the stop reason.
3. **The point of no return.** Take the earliest of those steps after which the run never puts the
   problem right. A mistake that the run corrects later is not decisive.
4. **Check against the passing run.** The step must explain the different outcome. A problem that
   the passing run also had does not explain it.

Which step to name, by cause:

| Cause | Step to name |
|---|---|
| wrong localization | the first edit in the wrong place |
| wrong fix | the edit that introduces the incorrect change that stays in the final patch |
| incomplete fix | the last edit to the fix, after which the missing part is never added |
| tests misread or not run | the test step whose result is misread or wrongly trusted; if no test runs after the last edit, the step that ends the attempt |
| budget exhausted | the first step of the detour that uses up the budget; if there is no single detour, the last step of the attempt |
| environment error | the step where the sandbox, a tool or the API fails |
| hand-off failure | the first step after the hand-off that repeats or discards earlier work |

If two steps qualify, name the earlier one. If two causes fit, pick the one that says what the
passing run did differently, and give a lower confidence.

## Conditions

| Condition | Allowed |
|---|---|
| manual | The files in `work/<pair>/` (raw traces, numbered step listings, final patches, gradings), an editor, grep, jq, diff, and `forkpoint show`, which prints one raw step in full. No language model, trace tool or Forkpoint output. |
| opus | The above, plus Opus's answer for the pair from condition B2 below (both traces). |
| forkpoint | The above, plus `forkpoint diff` (terminal report and HTML view). |
| langsmith / langfuse / docent | The above, plus that tool with both traces loaded. |

## Development set (Assignment 3 local runs)

The development set is fixed: 17 pairs from runs 1 to 5, with 7 distinct failing runs.
`python3 -m forkpoint plan` lists one timed session per failing run, in a fixed random order
(seed 2680). The plan includes pairs A and B from the proposal.

1. Do all 7 manual sessions **before** any Forkpoint ranking or Opus answer for these pairs has
   been seen, and before trying the trace tools. This is the "by-hand workflow, timed first"
   baseline. These labels are blind.
2. Run `python3 -m forkpoint session`. It writes the materials to `work/<pair>/` and waits.
   Opening the folder is not timed. The timer starts when you press Enter.
3. Diagnose in one sitting. Stop the timer as soon as you can name the step and the cause.
   Then record your confidence and a one-line reason. **Every manual session is capped at 10
   minutes on the timer.** At the cap, stop and answer with the best guess so far, confidence 1,
   and the word `capped` in the reason. Capped times are reported as censored at 10 minutes.
4. Write the label next, without a timer. Check the answer as long as you need, then save it as
   it is or edit it.
5. If a session is interrupted, press Ctrl-C (nothing is saved) and redo it later. Note the
   interruption in that session's reason. Never edit `data/sessions.csv` by hand.

After the 7 sessions:

- **One labeller.** I write every label myself. No second labeller is available, so agreement
  between labellers is not measured (see the change log). This is reported as a limitation. The
  patch-transplant check below is the independent check on labels with a patch-content cause.
- **Trace-tool capability check.** Pairs A and B go through LangSmith, Langfuse and Docent. The
  question: does the tool use the passing run to lead to the decisive step? These sessions are
  recorded with `--condition langsmith` (or langfuse, docent). They are not fresh diagnoses, so the
  tool flags them and they are reported separately.

Forkpoint's ranking weights and the stretch length k are fitted on the development labels only.
The Opus prompts may be checked for format errors on development pairs, but their wording is fixed
before any held-out run.

## Freeze

Before any held-out result is computed, commit Forkpoint and tag the commit `frozen`. Every
held-out score and session records the commit it ran on. A change to the ranking after the freeze
is reported as post-hoc and kept out of the headline results.

Blind held-out labelling may begin before the freeze, because held-out labels are never used for
fitting. They stay in their own file, and no score is computed from them before the freeze.

## Held-out set (Assignment 4 local runs)

The A4 runs use a different model (a self-hosted Qwen3.6-35B-A3B), different harness settings and
25 different SWE-bench Pro tasks. 20 tasks flip between pass and fail across the 15 graded runs.
I saw these runs during Assignment 4, but I never diagnosed them pair by pair.

**Draw.** With a fixed, recorded seed, pick 12 of the 20 flipping tasks (more, up to 20, if time
allows). For each task, draw:
- an accuracy pair: a random failing run with a random passing run;
- a pilot pair: a second, different failing run with a random passing run. Only tasks with at
  least two failing runs are eligible.

**Accuracy set.**
1. Label each accuracy pair's failing run blind, in a timed manual session (condition `manual`).
2. After the freeze, run Forkpoint once (it is deterministic) and Opus in all three conditions,
   three samples each, on every accuracy pair. Score them against the blind labels.
3. As a secondary analysis, score Forkpoint on every other passing partner of the same failing run.

**Timing pilot.**
1. Assign each pilot pair one condition (manual, opus, forkpoint) in a seeded, balanced random order.
2. Diagnose each pilot pair once, timed, under its condition.
3. Label it right after. Pilot labels made in the opus or forkpoint conditions are not blind, so
   correctness in those conditions is reported with that caveat, and checked against the transplant
   result where one exists.

The pilot has one participant (me). It is reported as a pilot, not as a user study.

## Opus conditions (addition B)

Every condition gets the same task statement, the same gradings (final and per attempt), the same
final patches, the same step numbering and the same answer format: the top 3 decisive-step
candidates in the failing run, each with a cause from the list above.

| Condition | Trace input |
|---|---|
| B1 failing only | The failing trace, every step in full |
| B2 both | Both traces, every step in full (the proposal's baseline) |
| B3 condensed | Only the stretches Forkpoint marks as divergent, with a few matched steps of context on each side |

**Models.**
- Claude Opus 5.5 (`claude-opus-5-5`) is the primary baseline. It is the model named in the
  proposal's claim. It runs in all three conditions, three samples per pair.
- Claude Fable 5.2 (`claude-fable-5-2`), Anthropic's most capable widely released model at the time
  of writing, runs in B2 and B3, three samples per pair. It checks that the claim does not depend
  on a weak baseline.
- Claude Haiku 5.5 (`claude-haiku-5-5`), the current Haiku-tier model and the cheapest of the
  three, runs in B2 and B3, three samples per pair. It shows how the result changes with a weaker
  model, and whether the condensed input lets a cheap model match a large one given full traces.

All three are Anthropic models; no model from another vendor is tested. All three run through the
Anthropic API (Message Batches) with effort set to `high` and every
other setting at its default. Record input and output tokens and the cost of each call. The prompts
live in `prompts/` and are committed before the freeze. The `opus` condition of the timing pilot
uses the Opus 5.5 answer from B2.

## Patch transplant (addition C)

For each pair, list the files where the two final patches differ. For each such file F:
1. Build a patch that is the failing patch with its changes to F replaced by the passing patch's
   changes to F (or with F's changes removed, if the passing run did not touch F).
2. Grade it with the offline grader for that suite
   (`evaluation_scripts/evaluate_one.sh <task> <patch>`): a pristine container, no network, hidden
   tests.
3. F is **causal** if the transplanted patch resolves the task.

Transplant results are a label-free check. They are used to:
- check that labels with a patch-content cause (wrong localization, incomplete fix, wrong fix)
  point at a step that edits, or fails to edit, a causal file;
- score file-level accuracy for Forkpoint and Opus.

They do not apply to budget, environment or hand-off failures. Pairs where no single-file
transplant resolves the task are reported as such.

## Metrics

- Top-1 and top-3 step accuracy against the blind label window.
- File-level accuracy against the transplant results.
- Timing pilot: time to answer, and correctness, per condition.
- Tokens, cost and running time per pair.
- Ablations: alignment versus a plain text diff of the tool calls, the signal groups used, and the
  ranking rule.

Headline numbers use held-out accuracy pairs only. Per-pair results are published alongside the
medians.

## Change log

- 2026-11-30: First version. Changes against the proposal:
  - The held-out set comes from existing A4 runs.
  - Labels belong to failing runs.
  - Held-out labels are blind, and timing is a separate pilot.
  - Opus runs in three conditions.
  - The patch-transplant check is added.
- 2026-11-30, before any session or result: the second labeller is dropped, because no second
  person is available. The proposal and the first version of this file had a classmate label 6
  development failing runs. All labels now come from one person, who also wrote the tool.
- 2026-12-01, before any session, model call or result:
  - Claude Fable 5.2 is added in B2 and B3 as a strongest-model check.
  - Claude Haiku 5.5 is added in B2 and B3 as the low end of the model range.
  - Effort is set to `high` for every model, instead of the API default. The default for Opus 5.5
    and Haiku 5.5 is `medium`, which would have run the baseline below full strength.
  - Calls go through the Message Batches API.
  - The section "How to find the decisive step" is added. It says which step to name for each
    cause, so that labels follow one convention. It was written with the same AI assistant that
    wrote Forkpoint's candidate rules, and after their first version existed. The conventions
    follow from the definition of the decisive step, but this order is reported as a threat to
    validity.
  - The manual condition names `forkpoint show` as allowed. It prints raw steps and derives nothing.
- 2026-12-05, before any session or result: a 10-minute cap on every manual session (development
  and held-out), because of the labeller's time. A capped session records its best guess with
  confidence 1 and `capped` in the reason; its time counts as censored at 10 minutes. The model
  baselines will run as direct API calls rather than Message Batches, because a batch can take
  up to 24 hours and the poster is on Dec 7. Prices differ (list rather than batch), tokens do not.
- 2026-12-05, after the 7 development sessions and the first fit, before the freeze: **one
  development label is relabelled post hoc.** The labeller's first session (pair
  `a3-t1-run3_v2_expert_retry-vs-run2_v2`, failing run `a3-t1-run2_v2`, confidence 1) was, in the
  labeller's own judgement, mislabelled while learning the materials. Before deciding to relabel,
  the labeller had seen the fit report's per-run table, which showed that Forkpoint's top 3 did
  not include the labelled window for this run. No candidate step, ranking or model answer for
  the run had been seen. The new label is appended with `python3 -m forkpoint relabel`; the
  original row stays in `data/labels.csv` and the timed session stands as the by-hand baseline.
  The relabel is not blind. Development results are reported with the relabel (primary) and
  with the original label (sensitivity row). No other label is changed.
- 2026-12-05, before the freeze: **fit procedure fixed.** Coordinate descent from the proposal's
  prior weights over a fixed grid; the number of parameters allowed to move (`--max-moves`) is
  chosen by leave-one-failing-run-out cross-validated top-3 rate, ties going to fewer moves. The
  rule was written down after a first sweep on the original labels (best CV at 3 moves) and
  before the sweep on the relabelled set that decides the frozen configuration.
- 2026-12-05, before any held-out model call: **the model baselines run through the Claude Code
  CLI in print mode** (`claude -p`, tools disabled, JSON-schema output) on the labeller's Claude
  subscription, because no API key is available. Same model ids, prompts, inputs and answer format
  as the API path. Differences, recorded per call: Claude Code's own system prompt precedes ours
  unless the CLI replaces it; effort is the CLI's default unless it can be set; cost is computed
  from the reported token counts at list price, not from a bill. One sample per model and
  condition is run first; samples 2 and 3 follow only if the subscription's rate limits allow,
  and the number of samples actually run is reported. Every record carries `transport: headless`.
- 2026-12-05, after the freeze and before any held-out label: **run `l9_lb1long` is excluded from
  held-out pairs, and its three pairs are redrawn.** The transplant check's controls flagged two
  accuracy pairs; the cause is that this run's source folder holds no final patch for any task
  (the dispatcher graded patch bytes it did not keep), so Forkpoint's file-state signals, the
  model prompts and the transplant check all saw an empty patch for it. The run's traces and
  recorded outcomes are intact, and a check of all 15 runs' recorded outcomes against their
  dispatcher logs found no error. Replacements were drawn with `random.Random(26801)`, uniformly
  among the task's runs with the required outcome and a non-empty final patch, excluding the
  accuracy pair's failing run for the pilot pair: accuracy a4-t10 `l9_lb1long`→`w2_deep100`
  (passing), accuracy a4-t20 `l9_lb1long`→`s3_nothink24_rep` (passing), pilot a4-t11
  `l9_lb1long`→`s4_nothink32` (failing). The original draw is kept as
  `data/heldout_draw_v1.csv`. Model answers and transplant results already computed for the two
  replaced accuracy pairs are kept under `superseded/` and not scored. No label for the replaced
  pairs had been written.
- 2026-12-05, after the freeze, while the held-out labelling was in progress (labels 1–3 of 12
  existed; no held-out answer or score was read before the 12th label): **model calls complete.**
  Held-out:
  12 accuracy pairs × 7 model–condition cells × 3 samples (252 records) plus the Opus B2 answer
  for the 4 pilot pairs; development: 17 pairs × 7 cells × 1 sample (119 records). No call was
  rate-limited and every answer parsed. Per record: effort `high` was set (`--effort high`), our
  system prompt replaced Claude Code's (`--system-prompt`), and the answering model was verified
  from the CLI's usage report. CLI version 2.1.281 for the first 45 held-out and 2 development
  records, 2.1.337 for the rest: 2.1.281 refused `claude-fable-5-2` (23 attempts) and rejected
  two B2 prompts as too long (2 attempts); those attempts are kept under
  `results/baseline/failed_attempts/`, are not scored, and the same cells succeeded under 2.1.337.
  The CLI makes two model turns per call (the answer, then the JSON-schema output), so the prompt
  is billed twice, once as a cache write and once as a cache read; `cost_usd` charges every billed
  input token at list price with no cache discount and is therefore an upper bound on the API
  cost; the CLI's own estimate is kept as `cost_cli_usd`. The CLI's side call to a Haiku model
  for the session title is recorded under `side_calls` and excluded from the cost. Scorer (an
  analysis module, not part of the frozen method): the record filename pattern now accepts the
  transport infix (`opus_B2_1.headless.json`), and the token column reports the billed input
  (uncached input + cache write + cache read) instead of the uncached part alone. Development-set
  scores with the model baselines were produced on 2026-12-05 (`results/score/a3/`).
- 2026-12-06, 00:45: **held-out labels complete; held-out scored.** 12 blind labels, one per
  accuracy pair, written 2026-12-05 22:13 to 2026-12-06 00:45 in the draw's order, by the one
  labeller, with the step listings and `forkpoint show` only. One session (a4-t9, pair 5) ran
  15.2 minutes: the session tool shows the elapsed time but does not stop the labeller at the cap,
  a tooling gap. Per the cap rule it is scored as capped, time censored at 10 minutes; its label
  stands as written, with the recorded confidence 2 rather than the cap rule's 1, since editing a
  label row by hand is not allowed. No other session exceeded the cap. The held-out score was
  run at 2026-12-06 00:47 with the ranking modules byte-identical to the `frozen` tag;
  Forkpoint's answers for the 10 pairs shared with the first draw are identical to the ones
  computed before any label existed (`results/superseded/score_a4_firstdraw/`). The poster's
  headline figure shows the pre-registered methods only (Forkpoint, its priors and text-diff
  variants, the seven model cells); the signal-group and strictness ablations are in
  `results/figures/a4/top3_by_method.png` and `results/score/a4/summary.md`. The timing table's
  "correct" column is tautological for the labelling sessions (their answer is the label) and is
  reported only for pilot conditions.
- 2026-12-06, after the held-out score: **`forkpoint diff` defaults to the frozen configuration.**
  Until now the command used the proposal's prior weights unless `--config` was given (the scores
  were always computed with the frozen `results/fit/config.json`, which `score` loads by itself).
  The default is CLI wiring in `forkpoint/__main__.py`; the ranking modules are unchanged. The
  poster's example answer is produced with the frozen configuration and saved under
  `results/examples/`; the pair is the first held-out accuracy pair, in draw order, whose blind
  label is in Forkpoint's top 3 (a rule fixed before looking at the outputs).
- 2026-12-06, after the held-out score, **exploratory and post-hoc (not a result):**
  `scripts/exploratory_budget.py` → `results/exploratory/budget_rule.md`. Six of the twelve
  held-out labels are "budget exhausted" at the failing run's last step. Forkpoint's budget
  candidate exists on those pairs but (a) its frozen weight (2.0) ranks it below the three
  file-state candidates at 4.5, and (b) the proposal's rule suppresses it when the passing run's
  attempt also ran out of budget, which in the Assignment 4 harness happens often (a passing run
  keeps iterating until the cap). Scoring both suites with the frozen configuration except budget
  weight 5.0 gives held-out 5/12 (42%), development unchanged 9/17; additionally dropping the
  suppression rule gives held-out 7/12 (58%, Wilson 32–81%) and development 11/17 (65%); the
  rule change alone, with every frozen weight unchanged, gives held-out 6/12 (50%) and
  development 10/17 (59%); the pre-registered sum rule gives 5/12 and 9/17. These
  variants were chosen after seeing the held-out labels and scores, so they are reported as a
  hypothesis for a pre-registered follow-up, not as Forkpoint's accuracy; the frozen result (4/12,
  33%) stands. The ranking modules were not changed; the script appends the candidate and re-ranks
  with the frozen `rank`.
- 2026-12-06, ~02:30, **pre-registered follow-up (optional; written before any new label):**
  Forkpoint v2 = the frozen configuration with one rule removed: the budget candidate is no longer
  suppressed when the passing run's attempt also ended on a budget reason. No weight changes.
  Rationale written here, before the test: in the Assignment 4 harness a passing run can hit the
  iteration cap after its patch is already correct, so the passing run's cap is not evidence
  against the failing run's budget exhaustion; and the labelling guide (written before the
  held-out labels) defines budget exhaustion from the failing run alone. Test set, if run: one
  accuracy pair for each of the 8 held-out tasks the draw did not use (t0, t1, t2, t12, t16, t19,
  t22, t24): failing run and passing partner drawn with `random.Random(26802)` among runs with a
  non-empty final patch, excluding `l9_lb1long`; labelled blind by the same labeller with the same
  guide, cap and tool (`show` only), BEFORE v2 is run on them. Metric: top-3 for v1 (frozen) and
  v2 on the 8 pairs, Wilson intervals, reported in the blog as a confirmatory test with n = 8;
  the labeller will by then have seen the held-out results, which is disclosed. The frozen result
  remains the pre-registered result; the poster shows only the frozen result.
- 2026-12-06: **timing pilot deferred to after the poster.** It will be run, if at all, between
  the poster session and the blog, with the frozen tool (v1) as the aid, by the labeller who by
  then has seen the held-out results; the poster omits the pilot line. Pilot sessions measure
  time only: the pilot pairs' failing runs have no blind label, so no accuracy is reported for
  them.
- 2026-12-06, ~05:40, **follow-up design fixed (supersedes the entry of ~02:30; written before
  any follow-up label exists):**
  - Forkpoint v2 = the frozen configuration with two rule changes and no weight change: (1) the
    budget candidate is not suppressed when the passing run's attempt also ended on a budget reason
    (rationale in the ~02:30 entry); (2) scores of several candidates at one step are summed (the
    `rule-sum` ablation, in the protocol since the proposal), because independent signals pointing
    at the same step are more evidence, not the same evidence. v2a = change (1) alone, secondary.
  - Follow-up pairs, `scripts/draw_followup.py` → `data/followup_draw.csv`, seed 26802, two strata
    among runs with a non-empty final patch, excluding `l9_lb1long` and already-labelled failing
    runs: (a) `followup-random`, one pair per held-out task the main draw did not use, failing run
    and passing partner uniform; (b) `followup-content`, every unlabelled failing run whose trace
    ends on `done` (submitted on its own, not at a cap), passing partner uniform. Stratum (b)
    exists because on capped runs the label is the last step by convention and no alignment can
    add anything; the hypothesis that the passing run helps can only be tested on runs that stopped
    by themselves.
  - Labels: by the same labeller, blind (step listings and `show` only, no `diff`, no model
    answer), same guide and cap, written to `data/labels_heldout.csv`, BEFORE v2 or any model is run
    on these pairs. The labeller has seen the main held-out results by now, which is disclosed.
  - Analysis, `scripts/score_followup.py` → `results/followup/`: top-3 (and top-1) for v1 (frozen),
    v2, v2a, the plain text diff and Opus B2 (one headless call per pair, same prompts), on all
    follow-up pairs and on stratum (b) alone, with Wilson intervals. Predictions: v2 > v1 on (a);
    v1 > text diff on (b). The poster shows the frozen result only; the blog reports both.
- 2026-12-06, ~06:20, during the follow-up labelling (4 of the random pairs labelled): **two
  follow-up pairs excluded.** `a4-t16-w2_deep100-vs-e1_earlystop` and
  `a4-t24-s3_nothink24_rep-vs-e1_earlystop` have a failing run with no tool calls at all (the
  `e1_earlystop` run has empty traces for tasks 16–24, so there is no step to label and nothing
  to align). They are marked `excluded` in `data/followup_draw.csv`; the draw order and seed are
  unchanged, so the pairs labelled before this finding stand. Stratum (a) has 6 pairs; the
  content stratum is unaffected. Rule added for any later draw: both traces need at least one
  tool call.
- 2026-12-06, ~06:35, during the follow-up labelling (6 random and 1 content pair labelled):
  **content stratum reduced to one pair per task** for time: the first pair of each task in draw
  order is labelled (8 tasks, 8 pairs); the other 5 (four more on t9, one more on t19) are
  optional and, if labelled, reported separately as additional pairs on already-covered tasks.
  Rule chosen before those labels exist.
- 2026-12-06, ~07:30: **follow-up labelling finished at 12 pairs**: the 6 usable random pairs and
  6 content-failure pairs on 5 tasks (t1, t2, t14, t19 twice, t21). The content pairs were not
  taken in draw order: the labeller took t1, t14, both t19 pairs and t21, then t2. Tasks t6, t7
  and t9 remain unlabelled for time. Scoring follows the ~05:40 design on the 12 labelled pairs;
  Opus B2 answers were produced after the labels.
- 2026-12-06, ~07:45, **post hoc, after all follow-up labels:** `scripts/pool_followup.py` pools the
  main held-out pairs and the follow-up pairs (24 fresh labelled pairs) and adds two trivial
  baselines that were not in the plan: "the last step of the failing run" (scored as a top-1
  answer) and "the last three steps" (scored as a top-3 answer). They are reported because 13 of
  the 24 labels fall within the last five steps of the failing run: under the labelling guide, a
  run that stops at its budget or submits an incomplete fix is labelled at or near its end. Any
  method's step accuracy on this harness has to be read against that baseline.
- 2026-12-06, ~22:00, before any pilot session: **two pilot pairs redrawn.** Session 2
  (`a4-t17-t2_nothink80_d29-vs-e1_earlystop`) has a failing run with no tool calls (the
  `e1_earlystop` gap found during the follow-up), and session 11
  (`a4-t14-t2_nothink80_d29-vs-r1_thinkretry`) has a failing run that was diagnosed by hand in the
  follow-up, so it would not be a fresh diagnosis. The failing run of each was redrawn with
  `random.Random(26803)`, uniformly among the task's failing runs with a non-empty patch, at least
  one tool call and no label; the passing partner, the order and the condition are unchanged:
  t17 → `s1_nothink`, t14 → `s2_nothink16`. The previous files are kept as
  `data/pilot_assignment_v2.csv` and `data/heldout_draw_v2.csv`. One Opus B2 answer was produced
  for the new t14 pair, as the aid of session 11. No pilot label is saved (time only).
- 2026-12-06, 22:40: **timing pilot finished**, 12 of 12 sessions (22:16–22:40), 4 per condition, none
  capped, no label saved. `scripts/score_pilot.py` → `results/pilot/`: median 63 s by hand, 59 s with
  the Opus answer, 75 s with Forkpoint. By then the labeller had seen the held-out and follow-up
  results, including that most labels are near the end of the run, and 10 of the 12 pilot answers
  are in the last five steps. `forkpoint score` now leaves pilot sessions out of its timing table, so
  that the by-hand labelling times are not mixed with the pilot's `manual` condition.
- 2026-12-09: **revision of the blog post after the instructor's review**, after the deadline. Post hoc,
  no change to Forkpoint, the labels or any pre-registered result. `scripts/exploratory_labels.py` and
  `scripts/exploratory_review.py` → `results/exploratory/`: the labelled step against the causal file,
  the causal file on the 3 pairs whose patches differ in more than one file (with the trivial answer that
  lists the differing files), top-1 next to top-3, the cost of the windows split into prompt size and
  model price, and the prompt-size ratio. The blog's step chart now also shows the "last three steps"
  guess, marked as added after the results (`scripts/blog_figures.py`). The poster figures are unchanged.
