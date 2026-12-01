import gzip
import unittest

from forkpoint.runs import all_pairs, load_runs
from forkpoint.session import PAIR_A, PAIR_B, dev_plan
from forkpoint.trace import read_trace, render


class Smoke(unittest.TestCase):
    def test_every_trace_parses_and_steps_match_tool_calls(self):
        traces = [tr for tr in load_runs() if tr.trace_path.exists()]
        self.assertGreater(len(traces), 0, "no imported runs; see README (Data)")
        for tr in traces:
            calls = sum('"event": "tool_call"' in line for line in gzip.open(tr.trace_path, "rt"))
            trace = read_trace(tr.trace_path)
            self.assertEqual(calls, len(trace.steps), tr.key)
            self.assertEqual([s.n for s in trace.steps], list(range(1, len(trace.steps) + 1)))
            render(trace)

    def test_instances_are_consistent_per_task(self):
        seen = {}
        for tr in load_runs():
            self.assertEqual(seen.setdefault((tr.suite, tr.task), tr.instance), tr.instance, tr.key)

    def test_development_set_matches_proposal(self):
        pairs = all_pairs("a3")
        self.assertEqual(len(pairs), 17)                       # proposal, Table 1
        self.assertEqual(len({p.failing.key for p in pairs}), 7)
        ids = {p.id for p in pairs}
        self.assertIn(PAIR_A, ids)
        self.assertIn(PAIR_B, ids)

    def test_plan_has_one_session_per_failing_run_and_is_stable(self):
        plan = dev_plan()
        self.assertEqual(len(plan), 7)
        self.assertEqual(len({p.failing.key for p in plan}), 7)
        self.assertEqual([p.id for p in plan], [p.id for p in dev_plan()])


if __name__ == "__main__":
    unittest.main()
