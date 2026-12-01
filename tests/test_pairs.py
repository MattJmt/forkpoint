"""Tests on the imported runs, and on the `diff` command's guard.

Nothing here prints or asserts which steps rank where: the development rankings stay unseen until
the manual sessions are done (docs/protocol.md). Held-out (a4) traces are only parsed into
signatures; they are never aligned or ranked here.
"""
import contextlib
import io
import os
import unittest
from unittest import mock

from forkpoint import diffcmd
from forkpoint.__main__ import main
from forkpoint.align import DIFF, NEAR, ONLY, SAME
from forkpoint.config import GROUP, SIGNALS, Config
from forkpoint.rank import diagnose_pair
from forkpoint.runs import DEV_SUITE, HELDOUT_SUITE, all_pairs, load_runs
from forkpoint.session import PAIR_A, dev_plan
from forkpoint.signature import load_trace, markers, signatures, stop_reason_by_attempt
from forkpoint.trace import read_trace

CATEGORIES = {"edit", "exploration", "test", "build", "vcs", "other", "done"}


class ImportedRuns(unittest.TestCase):
    def test_signatures_for_every_trace(self):
        """Every imported trace, development and held-out, reduces to signatures without an error."""
        runs = [tr for tr in load_runs() if tr.trace_path.exists()]
        self.assertGreater(len(runs), 0, "no imported runs; see README (Data)")
        for tr in runs:
            trace = load_trace(tr.trace_path)
            plain = read_trace(tr.trace_path)
            self.assertEqual([vars(s) for s in trace.steps], [vars(s) for s in plain.steps], tr.key)   # same steps
            self.assertEqual(len(trace.stop_steps), len(trace.stop_reasons), tr.key)
            self.assertEqual(trace.stop_steps, sorted(trace.stop_steps), tr.key)
            sigs = signatures(trace)
            self.assertEqual([s.n for s in sigs], [s.n for s in trace.steps], tr.key)
            for s in sigs:
                self.assertIn(s.category, CATEGORIES, tr.key)
                self.assertEqual(list(s.targets), sorted(set(s.targets)), tr.key)
                self.assertIn(s.outcome.status, ("ok", "error", "timeout"), tr.key)
            for m in markers(trace):
                self.assertTrue(1 <= m.step <= len(trace.steps), tr.key)
            for attempt in stop_reason_by_attempt(trace):
                self.assertIn(attempt, {s.attempt for s in trace.steps}, tr.key)

    def test_every_development_pair_aligns_and_ranks(self):
        pairs = all_pairs(DEV_SUITE)
        self.assertEqual(len(pairs), 17)
        for pair in pairs:
            d = diagnose_pair(pair)
            n_p, n_f = len(d.passing), len(d.failing)
            cols = d.alignment.columns
            self.assertEqual([c.p for c in cols if c.p is not None], list(range(1, n_p + 1)), pair.id)
            self.assertEqual([c.f for c in cols if c.f is not None], list(range(1, n_f + 1)), pair.id)
            value = {SAME: 3, NEAR: 1, DIFF: -1, ONLY: -1}
            self.assertEqual(d.alignment.score, sum(value[c.kind] for c in cols), pair.id)
            for c in d.candidates:
                self.assertTrue(1 <= c.step <= n_f, pair.id)
                self.assertIn(c.kind, GROUP, pair.id)
                self.assertTrue(c.reason and "\n" not in c.reason, pair.id)
            steps = [r.step for r in d.ranked]
            self.assertEqual(len(steps), len(set(steps)), pair.id)
            self.assertEqual(steps, [r.step for r in sorted(d.ranked, key=lambda r: (-r.score, r.step))], pair.id)
            for i, a in enumerate(steps):
                for b in steps[i + 1:]:
                    self.assertGreaterEqual(abs(a - b), d.config.min_gap, pair.id)
            self.assertLessEqual(len(d.top(3)), 3)
            again = diagnose_pair(pair)                              # no model, no randomness: identical output
            self.assertEqual((cols, d.candidates, d.ranked), (again.alignment.columns, again.candidates, again.ranked))

    def test_ablations_run_on_every_development_pair(self):
        variants = [Config(method="textdiff"), Config(rule="sum"), Config(rule="earliest"), Config(k=3),
                    *[Config().without(g) for g in SIGNALS], *[Config(signals=(g,)) for g in SIGNALS]]
        for pair in all_pairs(DEV_SUITE):
            for cfg in variants:
                d = diagnose_pair(pair, cfg)
                self.assertTrue(all(GROUP[c.kind] in cfg.signals for c in d.candidates), pair.id)
                self.assertTrue(all(1 <= r.step <= len(d.failing) for r in d.ranked), pair.id)


class DiffCommandGuard(unittest.TestCase):
    """`python3 -m forkpoint diff` must not show a ranking that the protocol says is still hidden."""
    def run_diff(self, pair_id, env):
        """Run the command with exactly `env` deciding the override, and capture what it would print."""
        clean = {k: v for k, v in os.environ.items() if k != diffcmd.UNBLIND_ENV}
        out = io.StringIO()
        with mock.patch.dict(os.environ, {**clean, **env}, clear=True), contextlib.redirect_stdout(out):
            main(["diff", pair_id])
        return out.getvalue()

    def test_development_pair_refused_while_sessions_are_open(self):
        with mock.patch.object(diffcmd, "sessions", return_value=[]):
            with self.assertRaises(SystemExit) as cm:
                self.run_diff(PAIR_A, {})
        message = str(cm.exception)
        self.assertIn("not shown", message)
        self.assertIn("7 of the 7", message)
        self.assertIn(diffcmd.UNBLIND_ENV, message)

    def test_one_open_session_is_enough_to_refuse(self):
        rows = [{"suite": p.suite, "task": str(p.task), "fail_run": p.failing.run} for p in dev_plan()[:-1]]
        with mock.patch.object(diffcmd, "sessions", return_value=rows):
            with self.assertRaises(SystemExit) as cm:
                self.run_diff(PAIR_A, {})
        self.assertIn("1 of the 7", str(cm.exception))

    def test_development_pair_shown_once_every_session_exists(self):
        rows = [{"suite": p.suite, "task": str(p.task), "fail_run": p.failing.run} for p in dev_plan()]
        with mock.patch.object(diffcmd, "sessions", return_value=rows):
            text = self.run_diff(PAIR_A, {})                         # captured, never printed
        self.assertTrue(text.startswith(f"pair {PAIR_A}\n"))
        self.assertIn("alignment (nw):", text)

    def test_override(self):
        with mock.patch.object(diffcmd, "sessions", return_value=[]):
            text = self.run_diff(PAIR_A, {diffcmd.UNBLIND_ENV: "1"})
        self.assertTrue(text.startswith(f"pair {PAIR_A}\n"))
        with mock.patch.object(diffcmd, "sessions", return_value=[]):
            with self.assertRaises(SystemExit):                      # only the exact value 1 unblinds
                self.run_diff(PAIR_A, {diffcmd.UNBLIND_ENV: "yes"})

    def test_held_out_pair_refused_before_the_freeze(self):
        held_out = all_pairs(HELDOUT_SUITE)
        if not held_out:
            self.skipTest("no held-out runs imported")
        with mock.patch.object(diffcmd, "_frozen", return_value=False), \
                mock.patch.object(diffcmd, "diagnose_pair", side_effect=AssertionError("must not be computed")):
            with self.assertRaises(SystemExit) as cm:
                self.run_diff(held_out[0].id, {})
        self.assertIn("frozen", str(cm.exception))

    def test_other_commands_do_not_load_the_ranking_code(self):
        import subprocess, sys
        code = ("import sys, io, contextlib\n"
                "from forkpoint.__main__ import main\n"
                "with contextlib.redirect_stdout(io.StringIO()):\n"
                "    main(['plan'])\n"
                "bad = [m for m in ('forkpoint.diffcmd', 'forkpoint.rank', 'forkpoint.align', 'forkpoint.candidates',\n"
                "                   'forkpoint.signature', 'forkpoint.config') if m in sys.modules]\n"
                "sys.exit(1 if bad else 0)\n")
        from forkpoint.runs import REPO
        self.assertEqual(subprocess.run([sys.executable, "-c", code], cwd=REPO).returncode, 0)


if __name__ == "__main__":
    unittest.main()
