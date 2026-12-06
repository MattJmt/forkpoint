"""Tests for the fit, the scoring, the statistics helpers and the figure script, on synthetic data only.

No test here reads data/labels.csv, data/sessions.csv or anything under results/: the development
labels are blind until the manual sessions are done (docs/protocol.md).
"""
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from forkpoint import fit as F
from forkpoint import score as S
from forkpoint.config import Config
from forkpoint.signature import RunTrace
from forkpoint.stats import Proportion, censored_median, median, proportion
from forkpoint.trace import Step

REPO = Path(__file__).resolve().parent.parent
PYTEST_OK = "============================== 5 passed in 0.31s =============================="
PYTEST_BAD = "========================= 2 failed, 3 passed in 0.40s ========================="


# --------------------------------------------------------------------------- synthetic runs

def step(n, tool, args=None, result="", is_error=False, attempt=0, tier="standard"):
    return Step(n=n, attempt=attempt, iteration=n, tier=tier, tool=tool, args=args or {}, result=result,
                is_error=is_error, ts="")


def bash(n, command, out="", code=0):
    return step(n, "bash", {"command": command}, f"{out}\n[exit code: {code}]", is_error=code != 0)


def read(n, path):
    return step(n, "read_file", {"path": path}, "     1\tx")


def edit(n, path):
    return step(n, "edit_file", {"path": path, "old_string": "a", "new_string": "b"}, f"Edited {path} (1 replacement).")


def done(n):
    return step(n, "done", {"summary": "s"}, "Session finished. Final changes:")


def trace(steps, reasons=("completed",)):
    fixed = [Step(**{**vars(s), "n": i}) for i, s in enumerate(steps, 1)]
    return RunTrace(steps=fixed, stop_reasons=list(reasons), stop_steps=[len(fixed)] * len(reasons))


def patch(*files):
    out = []
    for path, added in files:
        out += [f"diff --git a/{path} b/{path}", "index 111..222 100644", f"--- a/{path}", f"+++ b/{path}",
                "@@ -1,1 +1,2 @@", " context", f"+{added}"]
    return "\n".join(out) + "\n"


PASSING = trace([read(1, "/app/x.py"), edit(2, "/app/x.py"), bash(3, "pytest -q", PYTEST_OK), done(4)])
PASS_PATCH = patch(("x.py", "good"))

# Failing run 1: the decisive step is the misread failing test run (step 3). Three later edits to files
# only this run's patch changes are stronger candidates under the priors.
FAIL_1 = trace([read(1, "/app/x.py"), edit(2, "/app/x.py"), bash(3, "pytest -q", PYTEST_BAD, 1),
                read(4, "/app/y.py"), read(5, "/app/z.py"), edit(6, "/app/y.py"), read(7, "/app/w.py"),
                read(8, "/app/v.py"), edit(9, "/app/z.py"), read(10, "/app/u.py"), read(11, "/app/t.py"),
                edit(12, "/app/w.py"), done(13)])
FAIL_1_PATCH = patch(("x.py", "bad"), ("y.py", "y"), ("z.py", "z"), ("w.py", "w"))

# Failing run 2: the decisive step is the edit to the wrong file (step 4), which the priors rank first.
FAIL_2 = trace([read(1, "/app/x.py"), edit(2, "/app/x.py"), read(3, "/app/q.py"), edit(4, "/app/q.py"),
                read(5, "/app/r.py"), read(6, "/app/s.py"), read(7, "/app/t.py"), read(8, "/app/u.py"),
                bash(9, "pytest -q", PYTEST_BAD, 1), done(10)])
FAIL_2_PATCH = patch(("x.py", "good"), ("q.py", "q"))


def case(pair_id, fail_key, failing, fail_patch, label_step, pass_run="p1", role="accuracy", exact=True):
    window = (label_step, label_step) if exact else (max(1, label_step - 2), label_step + 2)
    return F.Case(pair_id, "syn", 1, fail_key, pass_run, fail_key.split("-")[-1], PASSING, failing, PASS_PATCH,
                  fail_patch, window, label_step, "tests misread or not run", role)


def cases():
    return [case("syn-t1-p1-vs-f1", "syn-t1-f1", FAIL_1, FAIL_1_PATCH, 3),
            case("syn-t1-p2-vs-f1", "syn-t1-f1", FAIL_1, FAIL_1_PATCH, 3, pass_run="p2"),
            case("syn-t1-p1-vs-f2", "syn-t1-f2", FAIL_2, FAIL_2_PATCH, 4)]


# --------------------------------------------------------------------------- stats

class StatsTests(unittest.TestCase):
    def test_wilson(self):
        lo, hi = Proportion(7, 10).wilson()
        self.assertAlmostEqual(lo, 0.397, places=3)
        self.assertAlmostEqual(hi, 0.892, places=3)
        self.assertEqual(Proportion(0, 0).wilson(), None)
        self.assertEqual(Proportion(0, 0).rate, None)
        self.assertEqual(Proportion(5, 5).wilson()[1], 1.0)

    def test_proportion_skips_blanks(self):
        p = proportion([1, 0, "", None, "1", True, False])
        self.assertEqual((p.hits, p.n), (3, 5))

    def test_medians(self):
        self.assertEqual(median([3, 1, 2]), 2)
        self.assertEqual(median([1, 2, 3, 4]), 2.5)
        self.assertEqual(median([]), None)
        self.assertEqual(censored_median([100, 200, 900], [False, False, True], 600), (200, False))
        self.assertEqual(censored_median([100, 700, 900], [False, True, True], 600), (600, True))
        self.assertEqual(censored_median([], [], 600), (None, False))


# --------------------------------------------------------------------------- fit

class FitTests(unittest.TestCase):
    def setUp(self):
        self.pres = [F.prepare(c) for c in cases()]

    def test_priors_miss_the_known_answer_and_the_fit_finds_it(self):
        r3, r1, n = F.rates(self.pres, Config())
        self.assertEqual(n, 3)
        self.assertLess(r3, 1.0)                        # run 1's pairs miss under the priors
        res = F.fit(self.pres)
        self.assertEqual(res.objective[0], 1.0)         # every pair hit in the top 3
        self.assertEqual(res.objective[1], 1.0)         # and in the top 1
        self.assertLessEqual(F.n_changes(res.config), 2)
        self.assertGreater(res.config.weight("outcome_worse"), Config().weight("outcome_worse"))
        self.assertTrue(res.trail)
        self.assertEqual(F.fit(self.pres).config, res.config)      # deterministic

    def test_max_moves_caps_the_parameters_moved(self):
        full = F.fit(self.pres)
        self.assertGreaterEqual(F.n_changes(full.config), 1)
        one = F.fit(self.pres, max_moves=1)
        self.assertEqual(F.n_changes(one.config), 1)
        self.assertEqual(one.objective[0], 1.0)                  # one move gets every pair into the top 3
        self.assertGreater(one.config.weight("outcome_worse"), Config().weight("outcome_worse"))
        zero = F.fit(self.pres, max_moves=0)                      # the cap binds: the priors miss, and nothing may move
        self.assertEqual((F.n_changes(zero.config), zero.trail), (0, []))
        self.assertLess(zero.objective[0], 1.0)
        self.assertEqual(zero.config, Config())
        cv = F.cross_validate(self.pres, max_moves=1)
        self.assertTrue(all(r["cv_changes"] <= 1 for r in cv["per_run"]))
        self.assertEqual(F.fit(self.pres, max_moves=1).config, one.config)       # deterministic
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "fit"
            F.run_fit(cases(), out, labels_path=Path(tmp) / "labels.csv", max_moves=1)
            self.assertIn("at most 1 parameter(s)", (out / "report.md").read_text())
            with open(out / "table.csv", newline="") as fh:
                fitted = next(csv.DictReader(fh))
            self.assertEqual(fitted["changes_from_priors"], "1")
            self.assertNotEqual(fitted["cv_top1_lo"], "")

    def test_fit_prefers_fewest_changes_when_the_priors_already_hit(self):
        only_run_2 = [p for p in self.pres if p.case.fail_key == "syn-t1-f2"]
        res = F.fit(only_run_2)
        self.assertEqual(F.n_changes(res.config), 0)
        self.assertEqual(res.trail, [])

    def test_unit_run_averages_per_failing_run(self):
        r3_pair, _, n_pair = F.rates(self.pres, Config(), "pair")
        r3_run, _, n_run = F.rates(self.pres, Config(), "run")
        self.assertEqual((n_pair, n_run), (3, 2))
        self.assertAlmostEqual(r3_pair, 1 / 3)
        self.assertAlmostEqual(r3_run, 1 / 2)

    def test_cross_validation_is_honest(self):
        cv = F.cross_validate(self.pres)
        self.assertEqual(cv["folds"], 2)
        self.assertEqual(cv["top3"].n, 3)
        self.assertLessEqual(cv["top3"].rate, F.fit(self.pres).objective[0])
        self.assertEqual({r["fail_key"] for r in cv["per_run"]}, {"syn-t1-f1", "syn-t1-f2"})

    def test_strict_and_variants(self):
        s = F.strict(Config())
        self.assertEqual((s.weight("edit_differs"), s.weight("unmatched_later"), s.min_gap, s.test_file_factor),
                         (0.0, 0.0, 1, 1.0))
        names = [n for n, _ in F.variants(Config())]
        self.assertIn("fitted textdiff", names)
        self.assertIn("fitted without file_state", names)
        self.assertEqual(len(names), 11)

    def test_run_fit_writes_report_config_and_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "fit"
            res = F.run_fit(cases(), out, labels_path=Path(tmp) / "labels.csv")
            self.assertEqual(Config.load(out / "config.json"), res.config)
            with open(out / "table.csv", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(rows[0]["variant"], "fitted")
            self.assertEqual(float(rows[0]["top3_rate"]), 1.0)
            self.assertNotEqual(rows[0]["cv_top3_rate"], "")
            report = (out / "report.md").read_text()
            self.assertIn("Leave-one-failing-run-out", report)
            self.assertIn("| outcome_worse |", report)
            with open(out / "per_run.csv", newline="") as fh:
                runs = list(csv.DictReader(fh))
            self.assertEqual(len(runs), 2)

    def test_hit_and_rank_helpers(self):
        class R:
            def __init__(self, s): self.step = s
        ranked = [R(10), R(4), R(7)]
        self.assertTrue(F.hit(ranked, (3, 5), 3))
        self.assertFalse(F.hit(ranked, (3, 5), 1))
        self.assertIsNone(F.hit(ranked, None, 3))
        self.assertEqual(F.label_rank(ranked, (6, 8)), 3)
        self.assertIsNone(F.label_rank(ranked, (1, 2)))

    def test_read_labels_missing_file(self):
        self.assertEqual(F.read_labels(Path("/nonexistent/labels.csv")), {})


# --------------------------------------------------------------------------- score

def write_model(root: Path, pair_id: str, model: str, cond: str, sample: int, steps, ok=True, cost=0.5, tokens=100000):
    d = root / pair_id
    d.mkdir(parents=True, exist_ok=True)
    rec = {"pair": pair_id, "model": model, "condition": cond, "sample": sample, "parsed_ok": ok,
           "answer": {"candidates": [{"step": s, "cause": "wrong fix", "reason": ""} for s in steps]} if ok else None,
           "input_tokens": tokens, "output_tokens": 500, "cost_usd": cost, "wall_s": 30.0,
           "error": "" if ok else "refusal", "parse_problem": ""}
    (d / f"{model}_{cond}_{sample}.json").write_text(json.dumps(rec))


def write_transplant(root: Path, pair_id: str, graded: dict, controls_agree=True):
    d = root / pair_id
    d.mkdir(parents=True, exist_ok=True)
    files = [{"file": f, "kind": "fail_only", "patch": f, "donor": "removed", "problems": [],
              "grade": None if r is None else {"resolved": r, "status": "graded", "seconds": 1.0}}
             for f, r in graded.items()]
    (d / "results.json").write_text(json.dumps({"pair": pair_id, "files": files, "controls_agree": controls_agree}))


class ScoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.base, self.trans = Path(self.tmp) / "baseline", Path(self.tmp) / "transplant"
        c1, c1b, c2 = cases()
        write_model(self.base, c1.pair_id, "opus", "B2", 1, [3, 6, 9])          # hit, top-1
        write_model(self.base, c1.pair_id, "opus", "B2", 2, [6, 9, 12])         # miss
        write_model(self.base, c1.pair_id, "opus", "B2", 3, [], ok=False)       # refusal: a miss
        write_model(self.base, c1.pair_id, "haiku", "B3", 1, [12, 3, 1], cost=0.01, tokens=20000)   # hit at rank 2
        write_transplant(self.trans, c1.pair_id, {"y.py": 0, "z.py": 1, "w.py": 0, "x.py": None})
        write_transplant(self.trans, c2.pair_id, {"q.py": 0})                   # graded, nothing causal
        self.cases = [c1, c1b, c2]

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_model_results_and_transplant_readers(self):
        recs = S.model_results(self.cases[0].pair_id, self.base)
        self.assertEqual([(r["model"], r["condition"], r["sample"]) for r in recs],
                         [("haiku", "B3", 1), ("opus", "B2", 1), ("opus", "B2", 2), ("opus", "B2", 3)])
        self.assertEqual(S.model_results("nope", self.base), [])
        self.assertEqual(S.transplant_result(self.cases[0].pair_id, self.trans), ("ok", ["z.py"]))
        self.assertEqual(S.transplant_result(self.cases[2].pair_id, self.trans), ("no causal file", []))
        self.assertEqual(S.transplant_result("nope", self.trans), ("missing", []))

    def test_rows_hits_files_and_aggregations(self):
        rows, notes = S.score_cases(self.cases, Config(), "first", self.base, self.trans)
        c1 = self.cases[0].pair_id
        fp = [r for r in rows if r["pair"] == c1 and r["method"] == "forkpoint"]
        self.assertEqual(len(fp), 1)
        self.assertEqual(fp[0]["aggregation"], "deterministic")
        self.assertEqual(fp[0]["cost_usd"], 0.0)
        self.assertEqual(fp[0]["transplant_status"], "ok")
        self.assertEqual(fp[0]["causal_files"], "z.py")
        self.assertIn(fp[0]["top3_hit"], (0, 1))
        self.assertEqual(fp[0]["file_hit_top3"], 1)                 # step 9 edits z.py and is in the priors' top 3
        samples = {r["sample"]: r for r in rows if r["pair"] == c1 and r["method"] == "opus:B2" and r["aggregation"] == "sample"}
        self.assertEqual((samples[1]["top1_hit"], samples[1]["top3_hit"], samples[1]["label_rank"]), (1, 1, 1))
        self.assertEqual((samples[2]["top1_hit"], samples[2]["top3_hit"]), (0, 0))
        self.assertEqual((samples[3]["top1_hit"], samples[3]["top3_hit"], samples[3]["parsed_ok"]), (0, 0, False))
        self.assertEqual(samples[1]["file_hit_top3"], 1)            # step 9 -> z.py
        self.assertEqual(samples[1]["files"], ";y.py;z.py")           # step 3 names no file, 6 -> y.py, 9 -> z.py
        aggs = {r["aggregation"]: r for r in rows if r["pair"] == c1 and r["method"] == "opus:B2" and r["aggregation"] != "sample"}
        self.assertEqual(set(aggs), {"first", "majority", "any"})
        self.assertEqual(aggs["first"]["top3_hit"], 1)
        self.assertEqual(aggs["majority"]["top3_hit"], 0)           # 1 of 3
        self.assertEqual(aggs["any"]["top3_hit"], 1)
        self.assertAlmostEqual(float(aggs["any"]["cost_usd"]), 1.5)
        self.assertEqual(float(aggs["first"]["cost_usd"]), 0.5)
        haiku = [r for r in rows if r["pair"] == c1 and r["method"] == "haiku:B3" and r["aggregation"] == "sample"][0]
        self.assertEqual((haiku["top1_hit"], haiku["top3_hit"], haiku["label_rank"]), (0, 1, 2))
        # the pair without model results and without a causal file has blanks, and the notes say so
        c2 = [r for r in rows if r["pair"] == self.cases[2].pair_id]
        self.assertTrue(all(r["family"] == "forkpoint" for r in c2))
        self.assertEqual(c2[0]["file_hit_top3"], "")
        self.assertEqual(c2[0]["transplant_status"], "no causal file")
        self.assertTrue(any("model baselines: 1 of 3" in n for n in notes))
        self.assertTrue(any("transplant: 2 of 3" in n for n in notes))
        self.assertFalse(any(n.startswith("labels") for n in notes))

    def test_summary_and_outputs(self):
        rows, notes = S.score_cases(self.cases, Config(), "first", self.base, self.trans)
        summary = S.summarize(rows, "first")
        head = {s["method"]: s for s in summary if s["headline"]}
        self.assertIn("forkpoint", head)
        self.assertIn("opus:B2", head)
        self.assertEqual(head["opus:B2"]["aggregation"], "first")
        self.assertEqual(head["forkpoint"]["top3_n"], 3)
        self.assertEqual(head["opus:B2"]["top3_n"], 1)              # model results exist for one pair only
        self.assertNotIn("", (head["forkpoint"]["top3_lo"], head["forkpoint"]["top3_hi"]))
        sample_rows = [s for s in summary if s["aggregation"] == "sample"]
        self.assertTrue(sample_rows and all(not s["headline"] for s in sample_rows))
        out = Path(self.tmp) / "score"
        sessions = [{"suite": "syn", "pair": self.cases[0].pair_id, "fail_run": "f1", "condition": "manual",
                     "seconds": "650.0", "step": "3", "cause": "tests misread or not run", "confidence": "1",
                     "note": "capped", "started_at": "", "repo_rev": ""},
                    {"suite": "syn", "pair": self.cases[2].pair_id, "fail_run": "f2", "condition": "manual",
                     "seconds": "120.0", "step": "9", "cause": "wrong fix", "confidence": "3", "note": "", "started_at": "",
                     "repo_rev": ""},
                    {"suite": "other", "pair": "x", "fail_run": "f", "condition": "manual", "seconds": "1", "step": "1",
                     "cause": "", "confidence": "1", "note": "", "started_at": "", "repo_rev": ""}]
        labels = {"syn-t1-f1": {"window_lo": "3", "window_hi": "3", "cause": "tests misread or not run"},
                  "syn-t1-f2": {"window_lo": "4", "window_hi": "4", "cause": "tests misread or not run"}}

        class P:                      # the small shape timing_rows needs: pair.failing.key
            def __init__(self, key): self.failing = type("T", (), {"key": key})()
        by_id = {c.pair_id: P(c.fail_key) for c in self.cases}
        timing = S.timing_rows("syn", labels, sessions, by_id)
        self.assertEqual(len(timing), 2)
        self.assertEqual([t["capped"] for t in timing], [1, 0])
        self.assertEqual([t["correct"] for t in timing], [1, 0])
        tsum = S.timing_summary(timing)
        self.assertEqual((tsum[0]["n"], tsum[0]["n_capped"], tsum[0]["median_censored"]), (2, 1, 1))
        meta = {"suite": "syn", "run_at": "now", "repo_rev": "test", "config_note": "PRIORS: test", "primary": "first",
                "n_cases": 3, "roles": "accuracy: 3"}
        S.write_outputs(out, rows, summary, timing, tsum, notes + [meta["config_note"]], meta)
        for name in ("per_pair.csv", "summary.csv", "timing.csv", "sessions_scored.csv", "summary.md", "meta.json"):
            self.assertTrue((out / name).exists(), name)
        md = (out / "summary.md").read_text()
        self.assertIn("Missing or partial inputs", md)
        self.assertIn("PRIORS", md)
        self.assertIn("censored", md)
        with open(out / "per_pair.csv", newline="") as fh:
            per = list(csv.DictReader(fh))
        self.assertEqual(per[0].keys() - set(S.PER_PAIR_FIELDS), set())

    def test_summary_with_no_labels_leaves_rates_blank(self):
        unl = [F.Case(c.pair_id, c.suite, c.task, c.fail_key, c.pass_run, c.fail_run, c.passing, c.failing,
                      c.pass_patch, c.fail_patch) for c in self.cases]
        rows, notes = S.score_cases(unl, Config(), "first", Path(self.tmp) / "none", Path(self.tmp) / "none")
        self.assertTrue(all(r["top3_hit"] == "" and r["file_hit_top3"] == "" for r in rows))
        s = S.summarize(rows, "first")[0]
        self.assertEqual((s["top3_rate"], s["top3_n"]), ("", 0))
        self.assertTrue(any(n.startswith("labels: 0 of 3") for n in notes))

    def test_score_command_refuses_heldout_before_the_freeze(self):
        tag = subprocess.run(["git", "-C", str(REPO), "tag", "-l", "frozen"], capture_output=True, text=True).stdout.strip()
        if tag or os.environ.get("FORKPOINT_UNBLIND") == "1" or not (REPO / "data" / "heldout_draw.csv").exists():
            self.skipTest("frozen tag present, unblinded, or no draw: the guard is not what is under test")
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run([sys.executable, "-m", "forkpoint", "score", "--suite", "a4", "--out", tmp],
                                  capture_output=True, text=True, cwd=str(REPO))
            self.assertEqual(proc.returncode, 3, proc.stderr)
            self.assertIn("frozen", proc.stderr)
            self.assertEqual(os.listdir(tmp), [])


# --------------------------------------------------------------------------- figures

class FiguresSmokeTest(unittest.TestCase):
    def test_figures_run_on_synthetic_csvs(self):
        venv_py = REPO / ".venv" / "bin" / "python"
        if not venv_py.exists() or subprocess.run([str(venv_py), "-c", "import matplotlib"], capture_output=True).returncode:
            self.skipTest("no .venv with matplotlib (scripts/requirements.txt)")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            base, trans = tmp / "baseline", tmp / "transplant"
            cs = cases()
            write_model(base, cs[0].pair_id, "opus", "B2", 1, [3, 6, 9])
            write_model(base, cs[0].pair_id, "fable", "B3", 1, [1, 2, 3], cost=0.3, tokens=15000)
            write_transplant(trans, cs[0].pair_id, {"z.py": 1})
            rows, notes = S.score_cases(cs, Config(), "first", base, trans)
            sessions = [{"suite": "syn", "pair": cs[0].pair_id, "fail_run": "f1", "condition": "manual", "seconds": "600",
                         "step": "3", "cause": "", "confidence": "1", "note": "capped", "started_at": "", "repo_rev": ""},
                        {"suite": "syn", "pair": cs[2].pair_id, "fail_run": "f2", "condition": "forkpoint", "seconds": "90",
                         "step": "4", "cause": "", "confidence": "2", "note": "", "started_at": "", "repo_rev": ""}]

            class P:
                def __init__(self, key): self.failing = type("T", (), {"key": key})()
            labels = {c.fail_key: {"window_lo": str(c.window[0]), "window_hi": str(c.window[1]), "cause": ""} for c in cs}
            timing = S.timing_rows("syn", labels, sessions, {c.pair_id: P(c.fail_key) for c in cs})
            S.write_outputs(tmp / "score", rows, S.summarize(rows, "first"), timing, S.timing_summary(timing), notes,
                            {"suite": "syn", "run_at": "", "repo_rev": "", "config_note": "", "primary": "first",
                             "n_cases": 3, "roles": ""})
            F.run_fit(cs, tmp / "fit", labels_path=tmp / "labels.csv")
            proc = subprocess.run([str(venv_py), str(REPO / "scripts" / "figures.py"), "--score-dir", str(tmp / "score"),
                                   "--fit-dir", str(tmp / "fit"), "--out", str(tmp / "fig")], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            made = sorted(p.name for p in (tmp / "fig").glob("*.png"))
            for name in ("top3_by_method.png", "top3_by_method_poster.png", "accuracy_vs_cost.png",
                         "input_tokens_by_condition.png", "time_by_condition.png", "development_ablations.png"):
                self.assertIn(name, made, proc.stdout)
            self.assertTrue(all((tmp / "fig" / p.replace(".png", ".pdf")).exists() for p in made))


if __name__ == "__main__":
    unittest.main()
