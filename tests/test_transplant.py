"""Transplant construction on synthetic patches, and the seeded held-out draw on a synthetic runs folder."""
from __future__ import annotations

import gzip
import json
import tempfile
import unittest
from pathlib import Path

from forkpoint.candidates import compare_patches
from forkpoint.heldout import draw, flipping_tasks, read_draw, write_draw
from forkpoint.transplant import parse_patch, safe_name, transplant, validate_patch


def block(path: str, old: list[str], new: list[str], ctx: list[str] = ("x",), new_file: bool = False) -> str:
    ctx = list(ctx)
    old_n, new_n = len(ctx) + len(old), len(ctx) + len(new)
    head = [f"diff --git a/{path} b/{path}"]
    if new_file:
        head += ["new file mode 100644", "index 0000000..1111111", "--- /dev/null", f"+++ b/{path}"]
    else:
        head += ["index 1111111..2222222 100644", f"--- a/{path}", f"+++ b/{path}"]
    body = [f"@@ -1,{old_n} +1,{new_n} @@"] + [f" {c}" for c in ctx] + [f"-{l}" for l in old] + [f"+{l}" for l in new]
    return "\n".join(head + body) + "\n"


FAIL = block("src/a.py", ["a0"], ["a1"]) + block("src/b.py", ["b0"], ["b_fail"]) + block("src/c.py", [], ["c_fail"])
PASS = block("src/a.py", ["a0"], ["a1"]) + block("src/b.py", ["b0"], ["b_pass"]) + block("src/d.py", [], ["d_pass"], new_file=True)


class ParseAndValidate(unittest.TestCase):
    def test_round_trip(self):
        self.assertEqual(parse_patch(FAIL).text(), FAIL)
        self.assertEqual([b.path for b in parse_patch(FAIL).blocks], ["src/a.py", "src/b.py", "src/c.py"])

    def test_preamble_kept(self):
        text = "From: someone\nSubject: fix\n\n" + FAIL
        p = parse_patch(text)
        self.assertEqual(p.preamble, ["From: someone", "Subject: fix"])
        self.assertEqual(p.text(), "From: someone\nSubject: fix\n" + FAIL)

    def test_well_formed(self):
        self.assertEqual(validate_patch(FAIL), [])
        self.assertEqual(validate_patch(PASS), [])

    def test_broken_hunk_count(self):
        broken = FAIL.replace("@@ -1,2 +1,2 @@", "@@ -1,2 +1,3 @@", 1)
        problems = validate_patch(broken)
        self.assertEqual(len(problems), 1)
        self.assertIn("hunk 1", problems[0])

    def test_missing_header(self):
        broken = FAIL.replace("+++ b/src/a.py\n", "", 1)
        self.assertTrue(any("missing ---/+++" in p for p in validate_patch(broken)))

    def test_no_newline_marker_ok(self):
        text = block("f", ["o"], ["n"]).rstrip("\n") + "\n\\ No newline at end of file\n"
        self.assertEqual(validate_patch(text), [])


class Transplant(unittest.TestCase):
    def setUp(self):
        self.diff = compare_patches(PASS, FAIL)

    def test_classification(self):
        self.assertEqual(self.diff.pass_only, ("src/d.py",))
        self.assertEqual(self.diff.fail_only, ("src/c.py",))
        self.assertEqual(self.diff.both_differ, ("src/b.py",))
        self.assertEqual(self.diff.both_same, ("src/a.py",))

    def test_both_differ_replaced(self):
        out = transplant(FAIL, PASS, "src/b.py")
        self.assertIn("+b_pass", out)
        self.assertNotIn("+b_fail", out)
        self.assertIn("+c_fail", out)                       # other failing blocks untouched
        self.assertEqual([b.path for b in parse_patch(out).blocks], ["src/a.py", "src/b.py", "src/c.py"])
        self.assertEqual(validate_patch(out), [])

    def test_fail_only_removed(self):
        out = transplant(FAIL, PASS, "src/c.py")
        self.assertNotIn("src/c.py", out)
        self.assertEqual([b.path for b in parse_patch(out).blocks], ["src/a.py", "src/b.py"])
        self.assertIn("+b_fail", out)
        self.assertEqual(validate_patch(out), [])

    def test_pass_only_appended(self):
        out = transplant(FAIL, PASS, "src/d.py")
        blocks = parse_patch(out).blocks
        self.assertEqual([b.path for b in blocks], ["src/a.py", "src/b.py", "src/c.py", "src/d.py"])
        self.assertIn("new file mode 100644", blocks[-1].text())
        self.assertEqual(validate_patch(out), [])

    def test_duplicate_blocks_for_one_file(self):
        fail = FAIL + block("src/b.py", ["b9"], ["b_fail2"])
        out = transplant(fail, PASS, "src/b.py")
        self.assertEqual([b.path for b in parse_patch(out).blocks].count("src/b.py"), 1)
        self.assertNotIn("b_fail", out)

    def test_untouched_file_is_identity(self):
        self.assertEqual(transplant(FAIL, PASS, "src/a.py"), FAIL)

    def test_empty_failing_patch(self):
        out = transplant("", PASS, "src/d.py")
        self.assertEqual([b.path for b in parse_patch(out).blocks], ["src/d.py"])

    def test_safe_name(self):
        self.assertEqual(safe_name("src/pkg/a b.go"), "src__pkg__a_b.go")


def make_runs(root: Path, outcomes: dict[str, dict[int, str]]) -> None:
    """outcomes: run -> {task: 'PASS'|'FAIL'}; writes run.json and empty traces for suite a4."""
    for run, tasks in outcomes.items():
        d = root / "a4" / run
        d.mkdir(parents=True)
        meta = {"suite": "a4", "run": run, "tasks": {}}
        for t, o in tasks.items():
            meta["tasks"][str(t)] = {"instance": f"inst{t}", "outcome": o, "failing": 0 if o == "PASS" else 1,
                                     "total": 1, "attempts": []}
            with gzip.open(d / f"trace_{t}.jsonl.gz", "wt") as fh:
                fh.write("")
        (d / "run.json").write_text(json.dumps(meta))


class Draw(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name) / "runs"
        make_runs(root, {
            "r1": {0: "PASS", 1: "FAIL", 2: "PASS", 3: "PASS"},
            "r2": {0: "FAIL", 1: "FAIL", 2: "PASS", 3: "FAIL"},
            "r3": {0: "FAIL", 1: "PASS", 2: "PASS", 3: "PASS"},
            "r4": {0: "PASS", 1: "FAIL", 2: "PASS", 3: "PASS"},
        })
        self.root = root

    def tearDown(self):
        self.tmp.cleanup()

    def test_flipping_and_eligible(self):
        tasks = flipping_tasks(root=self.root)
        self.assertEqual(sorted(tasks), [0, 1, 3])                  # task 2 never fails
        self.assertEqual(len(tasks[0][1]), 2)                        # two failing runs
        self.assertEqual(len(tasks[3][1]), 1)                        # one: not eligible

    def test_draw_is_seeded_and_valid(self):
        a = draw(2680, n_tasks=12, root=self.root)
        b = draw(2680, n_tasks=12, root=self.root)
        self.assertEqual([(d.role, d.pair.id) for d in a], [(d.role, d.pair.id) for d in b])
        self.assertEqual(sorted({d.pair.task for d in a}), [0, 1])  # only tasks with >= 2 failing runs
        by_task = {}
        for d in a:
            by_task.setdefault(d.pair.task, {})[d.role] = d.pair
        for t, roles in by_task.items():
            self.assertEqual(set(roles), {"accuracy", "pilot"})
            self.assertNotEqual(roles["accuracy"].failing.run, roles["pilot"].failing.run)
            self.assertEqual(roles["accuracy"].failing.outcome, "FAIL")
            self.assertEqual(roles["accuracy"].passing.outcome, "PASS")
        c = draw(1, n_tasks=12, root=self.root)
        self.assertEqual(len(c), len(a))

    def test_write_refuses_overwrite(self):
        rows = draw(2680, root=self.root)
        path = Path(self.tmp.name) / "draw.csv"
        write_draw(rows, 2680, path)
        self.assertEqual(len(read_draw(path)), len(rows))
        self.assertEqual({r["seed"] for r in read_draw(path)}, {"2680"})
        with self.assertRaises(SystemExit):
            write_draw(rows, 2680, path)
        write_draw(rows, 2680, path, force=True)


if __name__ == "__main__":
    unittest.main()
