"""Tests for the condensed view (B3), the HTML view and the baseline prompt builder.

The synthetic pair is invented. The tests on real development pairs only check that the views
render; they never print or assert anything about which steps rank.
"""
from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

from forkpoint.condense import condense, render_full, select_stretches
from forkpoint.config import Config
from forkpoint.html import render_html, split_patch
from forkpoint.rank import diagnose, diagnose_pair
from forkpoint.runs import REPO, all_pairs
from forkpoint.trace import Step, Trace


def step(n, tool, args, result="ok", is_error=False, attempt=0, tier="standard"):
    return Step(n=n, attempt=attempt, iteration=n, tier=tier, tool=tool, args=args, result=result,
                is_error=is_error, ts="")


def synthetic_pair():
    shared = [("read_file", {"path": "/app/src/a.py"}), ("search", {"pattern": "foo", "path": "/app/src"}),
              ("read_file", {"path": "/app/src/b.py"}), ("bash", {"command": "ls /app/src"}),
              ("read_file", {"path": "/app/README.md"}), ("bash", {"command": "cat /app/setup.py"})]
    p, f = [], []
    for i, (tool, a) in enumerate(shared, 1):
        p.append(step(i, tool, a))
        f.append(step(i, tool, a))
    n = len(shared)
    p += [step(n + 1, "edit_file", {"path": "/app/src/a.py", "old": "x", "new": "y"}, "edited"),
          step(n + 2, "edit_file", {"path": "/app/src/b.py", "old": "x", "new": "y"}, "edited"),
          step(n + 3, "bash", {"command": "pytest tests/"}, "5 passed"),
          step(n + 4, "done", {"summary": "fixed"}, "Session finished")]
    f += [step(n + 1, "edit_file", {"path": "/app/src/a.py", "old": "x", "new": "z"}, "edited"),
          step(n + 2, "bash", {"command": "pytest tests/"}, "1 failed, 4 passed", is_error=True),
          step(n + 3, "read_file", {"path": "/app/src/c.py"}),
          step(n + 4, "read_file", {"path": "/app/src/d.py"}),
          step(n + 5, "read_file", {"path": "/app/src/e.py"}),
          step(n + 6, "read_file", {"path": "/app/src/f.py"}),
          step(n + 7, "read_file", {"path": "/app/src/g.py"}),
          step(n + 8, "done", {"summary": "gave up"}, "Session finished")]
    pass_patch = ("diff --git a/src/a.py b/src/a.py\n--- a/src/a.py\n+++ b/src/a.py\n@@ -1 +1 @@\n-x\n+y\n"
                  "diff --git a/src/b.py b/src/b.py\n--- a/src/b.py\n+++ b/src/b.py\n@@ -1 +1 @@\n-x\n+y\n")
    fail_patch = "diff --git a/src/a.py b/src/a.py\n--- a/src/a.py\n+++ b/src/a.py\n@@ -1 +1 @@\n-x\n+z\n"
    return Trace(steps=p, stop_reasons=["done"]), Trace(steps=f, stop_reasons=["max_iterations"]), pass_patch, fail_patch


class Condense(unittest.TestCase):
    def setUp(self):
        self.passing, self.failing, self.pp, self.fp = synthetic_pair()
        self.d = diagnose(self.passing, self.failing, self.pp, self.fp, Config())

    def test_render_full_has_every_step_and_markers(self):
        text = render_full(self.failing)
        for s in self.failing.steps:
            self.assertIn(f"step {s.n}  attempt", text)
        self.assertIn("---- attempt 0 ----", text)
        self.assertIn("stop reasons: max_iterations", text)

    def test_condensed_keeps_divergence_and_omits_the_shared_prefix(self):
        c = condense(self.d, self.passing, self.failing, context=2)
        self.assertEqual((c.n_pass, c.n_fail), (10, 14))
        self.assertGreaterEqual(len(c.stretches), 1)
        shown = {n for s in c.stretches for n in s.f_steps}
        self.assertTrue({7, 8, 9, 10, 11, 12, 13, 14} <= shown)        # the whole divergent tail
        self.assertNotIn(1, shown)                                      # the shared prefix is omitted
        self.assertNotIn(2, shown)
        self.assertIn("[omitted:", c.text)
        self.assertIn("Stretch 1 of", c.text)
        self.assertIn("F    8  bash", c.text)                            # listing format and numbering kept
        self.assertIn("| 1 failed, 4 passed", c.text)                    # excerpt for the bad result
        self.assertLess(len(c.text), len(render_full(self.passing) + render_full(self.failing)))
        for word in ("score", "candidate", "rank"):
            self.assertNotIn(word, c.text.lower())                      # no Forkpoint verdicts leak into B3

    def test_stretches_are_contiguous_and_cover_chosen_steps(self):
        st = select_stretches(self.d.alignment, {8, 9})
        self.assertEqual(len(st), 1)
        self.assertTrue({8, 9} <= set(st[0].f_steps))
        self.assertEqual(st[0].hi - st[0].lo + 1, len(self.d.alignment.columns[st[0].lo:st[0].hi + 1]))

    def test_html_renders_with_marks_and_patches(self):
        page = render_html(type("P", (), {"id": "syn", "passing": _tr("p"), "failing": _tr("f")})(),
                           self.d, self.passing, self.failing, self.pp, self.fp)
        self.assertTrue(page.startswith("<!DOCTYPE html>"))
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)
        self.assertIn('id="f8"', page)
        self.assertIn('class="badge"', page)
        self.assertIn("only the passing patch", page)                   # src/b.py
        self.assertIn("both, differently", page)                        # src/a.py
        self.assertIn('class="folded"', page)                           # the 6 shared steps collapse
        self.assertEqual(set(split_patch(self.pp)), {"src/a.py", "src/b.py"})


def _tr(run):
    return type("T", (), {"run": run, "task": 0, "instance": "synthetic", "outcome": "FAIL" if run == "f" else "PASS",
                          "failing": 1 if run == "f" else 0, "total": 5, "attempts": []})()


class RealPairsRender(unittest.TestCase):
    """Every development pair condenses and renders. Nothing about the result is printed or asserted."""

    def test_every_dev_pair_condenses_and_renders(self):
        from forkpoint.signature import load_trace
        for pair in all_pairs("a3"):
            d = diagnose_pair(pair)
            passing, failing = load_trace(pair.passing.trace_path), load_trace(pair.failing.trace_path)
            c = condense(d, passing, failing)
            self.assertGreater(c.shown_fail, 0)
            self.assertLessEqual(c.shown_fail, c.n_fail)
            self.assertLess(len(c.text), len(render_full(passing)) + len(render_full(failing)))
            page = render_html(pair, d, passing, failing, "", "")
            self.assertGreater(len(page), 1000)


class BaselinePrompts(unittest.TestCase):
    """The prompt builder fills every placeholder; no model call is made."""

    @classmethod
    def setUpClass(cls):
        import sys
        spec = importlib.util.spec_from_file_location("baseline", REPO / "scripts" / "baseline.py")
        cls.b = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.b     # dataclasses resolve annotations through sys.modules
        spec.loader.exec_module(cls.b)

    def test_prompts_fill_and_differ_by_condition(self):
        if not (REPO / "data" / "tasks.json").exists():
            self.skipTest("data/tasks.json missing")
        pair = all_pairs("a3")[0]
        sizes = {}
        for cond in ("B1", "B2", "B3"):
            system, user, info = self.b.build_prompts(pair, cond)
            self.assertNotIn("${", user)
            self.assertIn("wrong localization", system)
            self.assertIn(pair.failing.run, user)
            sizes[cond] = len(user)
        self.assertLess(sizes["B1"], sizes["B2"])
        self.assertLess(sizes["B3"], sizes["B2"])

    def test_answer_parsing_and_cost(self):
        ok, problem = self.b.parse_answer('{"candidates":[{"step":3,"cause":"wrong fix","reason":"r"},'
                                          '{"step":5,"cause":"incomplete fix","reason":"r"},'
                                          '{"step":9,"cause":"budget exhausted","reason":"r"}]}', 10)
        self.assertEqual(problem, "")
        self.assertEqual([c["step"] for c in ok["candidates"]], [3, 5, 9])
        bad, problem = self.b.parse_answer('{"candidates":[{"step":30,"cause":"nope","reason":"r"}]}', 10)
        self.assertIn("outside", problem)
        self.assertIn("unknown cause", problem)
        self.assertAlmostEqual(self.b.cost_usd("claude-opus-5-5", 1_000_000, 10_000, "direct"), 4.2)
        self.assertAlmostEqual(self.b.cost_usd("claude-opus-5-5", 1_000_000, 10_000, "batch"), 2.1)
        self.assertAlmostEqual(self.b.cost_usd("claude-haiku-5-5", 200_000, 0, "direct"), 0.1)
        self.assertEqual(self.b.MATRIX["opus"], ("B1", "B2", "B3"))
        self.assertEqual(self.b.MATRIX["haiku"], ("B2", "B3"))


if __name__ == "__main__":
    unittest.main()
