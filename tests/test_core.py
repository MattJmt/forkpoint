"""Unit tests for signatures, alignment, candidates and ranking, on small synthetic traces."""
import functools
import random
import unittest

from forkpoint.align import DIFF, NEAR, ONLY, SAME, align, pair_kind, targets_overlap, text_diff
from forkpoint.candidates import (compare_patches, file_state_candidates, outcome_candidates, patch_files,
                                  phase_candidates, unmatched_candidates, unmatched_stretches)
from forkpoint.config import DEFAULT_WEIGHTS, GROUP, SIGNALS, Config
from forkpoint.rank import diagnose, rank
from forkpoint.candidates import Candidate
from forkpoint.signature import (RunTrace, classify_shell, is_test_path, markers, norm_path, parse_test_counts,
                                 signature, signatures, split_command, stop_reason_by_attempt)
from forkpoint.trace import Step, Trace


# --------------------------------------------------------------------------- builders

def step(n, tool, args=None, result="", is_error=False, attempt=0, tier="standard"):
    return Step(n=n, attempt=attempt, iteration=n, tier=tier, tool=tool, args=args or {}, result=result,
                is_error=is_error, ts="")


def bash(n, command, out="", code=0, **kw):
    return step(n, "bash", {"command": command}, f"{out}\n[exit code: {code}]", is_error=code != 0, **kw)


def read(n, path, **kw):
    return step(n, "read_file", {"path": path}, "     1\tx", **kw)


def edit(n, path, error=False, **kw):
    return step(n, "edit_file", {"path": path, "old_string": "a", "new_string": "b"},
                "ERROR: old_string was not found" if error else f"Edited {path} (1 replacement).", is_error=error, **kw)


def done(n, **kw):
    return step(n, "done", {"summary": "s"}, "Session finished. Final changes:", **kw)


def trace(steps, reasons=(), stops=None):
    """Steps are renumbered 1..n, so a test can list them in order without counting."""
    fixed = [Step(**{**vars(s), "n": i}) for i, s in enumerate(steps, 1)]
    return RunTrace(steps=fixed, stop_reasons=list(reasons),
                    stop_steps=list(stops) if stops is not None else [len(fixed)] * len(reasons))


def patch(*files):
    """A minimal git diff. Each file is (path, added line)."""
    out = []
    for path, added in files:
        out += [f"diff --git a/{path} b/{path}", "index 111..222 100644", f"--- a/{path}", f"+++ b/{path}",
                "@@ -1,1 +1,2 @@", " context", f"+{added}"]
    return "\n".join(out) + "\n"


PYTEST_OK = "============================== 5 passed in 0.31s =============================="
PYTEST_BAD = "========================= 2 failed, 3 passed in 0.40s ========================="


# --------------------------------------------------------------------------- signatures

class SignatureTests(unittest.TestCase):
    def test_file_tools(self):
        s = signature(read(1, "/app/scanner/utils.go"))
        self.assertEqual((s.tool, s.category, s.targets), ("read_file", "exploration", ("scanner/utils.go",)))
        s = signature(edit(2, "scanner/utils.go"))
        self.assertEqual((s.category, s.targets, s.outcome.kind), ("edit", ("scanner/utils.go",), "ok"))
        self.assertEqual(signature(edit(3, "/app/a.go", error=True)).outcome.kind, "error")
        s = signature(step(4, "write_file", {"path": "/app/new.py", "content": "x"}, "Created new.py (1 lines)."))
        self.assertEqual((s.category, s.targets), ("edit", ("new.py",)))
        a = signature(step(5, "search", {"pattern": "foo", "path": "/app/src"}, "src/a.ts:1: foo"))
        b = signature(step(6, "search", {"pattern": "bar", "path": "/app/src"}, "No matches found."))
        self.assertEqual((a.category, a.targets), ("exploration", ("src",)))
        self.assertNotEqual(a.key, b.key)                       # a different pattern is a different action
        self.assertEqual(signature(done(7)).category, "done")
        self.assertEqual(signature(step(8, "mystery", {"x": 1})).category, "other")
        self.assertEqual(signature(step(9, "edit_file", {"old_string": "a"}, "ERROR", True)).targets, ())

    def test_same_file_gives_same_key_whatever_the_line_range(self):
        a = signature(step(1, "read_file", {"path": "/app/a.go", "start_line": 1, "end_line": 50}))
        b = signature(step(9, "read_file", {"path": "a.go", "start_line": 200}))
        self.assertEqual(a.key, b.key)

    def test_shell_categories(self):
        cases = {
            "cd /app && python -m pytest pkg/tests/test_x.py -q -x 2>&1 | tail -40": ("test", ("pkg/tests/test_x.py",)),
            "cd /app && go test ./scanner/ -run 'TestA/sub' -v 2>&1 | head -80": ("test", ("scanner",)),
            "cd /app && npx jest test/utils/a-test.ts --no-coverage": ("test", ("test/utils/a-test.ts",)),
            "cd /app/web && yarn test src/a.test.ts": ("test", ("web/src/a.test.ts",)),
            "cd /app && go build ./internal/metrics/... 2>&1": ("build", ("internal/metrics",)),
            "cd /app && timeout 300 go vet ./...": ("build", (".",)),
            "cd /app && python -m py_compile a/b.py && echo OK": ("build", ("a/b.py",)),
            "cd /app && npx tsc --noEmit": ("build", ()),
            "ls -la /app": ("exploration", (".",)),
            'grep -rn "foo\\|bar" /app/src --include="*.py" | head -30': ("exploration", ("src",)),
            'find /app/src -type f -name "*.ts" | xargs grep -l "x|y"': ("exploration", ("src",)),
            "sed -n '10,20p' /app/lib/x.go": ("exploration", ("lib/x.go",)),
            "cd /app && git diff --stat": ("vcs", ()),
            "cd /app && git checkout -- internal/config.go": ("vcs", ("internal/config.go",)),
            "sed -i 's/a/b/' /app/lib/x.go": ("edit", ("lib/x.go",)),
            "echo hello >> /app/notes.txt": ("edit", ("notes.txt",)),
            "rm /app/a.go 2>/dev/null; cat > /app/a.go << 'EOF'\npackage a\nfunc f() { if x && y || z { } }\nEOF":
                ("edit", ("a.go",)),
            "mkdir -p /work/scratch && cat > /work/scratch/t.py << 'EOF'\nprint('a && b; c | d')\nEOF\n"
            "python /work/scratch/t.py": ("other", ("/work/scratch/t.py",)),
            "go test ./... > /tmp/out.txt 2>&1; tail -5 /tmp/out.txt": ("test", (".",)),
            "": ("other", ()),
        }
        for command, (category, targets) in cases.items():
            got = classify_shell(command)
            self.assertEqual((got[0], got[2]), (category, targets), command)

    def test_inline_code_matches_only_itself(self):
        a = signature(bash(1, 'cd /app && python -c "print(1)"'))
        b = signature(bash(2, 'cd /app && python -c "print(2)"'))
        c = signature(bash(3, 'cd /app  &&  python -c "print(1)"'))
        self.assertEqual(a.category, "other")
        self.assertNotEqual(a.key, b.key)
        self.assertEqual(a.key, c.key)                          # whitespace does not matter

    def test_split_command_respects_quotes_heredocs_and_redirections(self):
        segs = split_command("cd /app && grep -n 'a && b | c' x.py 2>&1 | head -5 > /tmp/o.txt # note; more")
        self.assertEqual([s.words for s in segs], [["cd", "/app"], ["grep", "-n", "a && b | c", "x.py"], ["head", "-5"]])
        self.assertEqual(segs[-1].writes, ["/tmp/o.txt"])
        segs = split_command("cat $(go env GOMODCACHE)/m/x.go; echo \"a;b\"\nls")
        self.assertEqual([s.words[0] for s in segs], ["cat", "echo", "ls"])
        self.assertEqual(split_command("cat > f.txt << EOF\n; rm -rf / && boom\nEOF\nls")[1].words, ["ls"])
        self.assertEqual(split_command("echo 'unterminated"), split_command("echo 'unterminated"))   # no crash

    def test_paths(self):
        self.assertEqual(norm_path("/app/constant/"), "constant")
        self.assertEqual(norm_path("/app"), ".")
        self.assertEqual(norm_path("./..."), ".")
        self.assertEqual(norm_path("./scanner/..."), "scanner")
        self.assertEqual(norm_path("src/**/*.ts"), "src")
        self.assertEqual(norm_path("a/b.py::TestX::test_y"), "a/b.py")
        self.assertEqual(norm_path("x.go:120"), "x.go")
        self.assertEqual(norm_path("b.ts", cwd="web"), "web/b.ts")
        self.assertEqual(norm_path("/work/scratch/t.py"), "/work/scratch/t.py")
        self.assertTrue(norm_path("$(go env GOMODCACHE)/m/x.go").startswith("~ext/"))
        self.assertTrue(norm_path("../other/x").startswith("~ext/"))
        self.assertTrue(is_test_path("scanner/utils_test.go") and is_test_path("pkg/tests/test_x.py")
                        and is_test_path("test/a-test.ts") and is_test_path("src/a.spec.tsx"))
        self.assertFalse(is_test_path("scanner/utils.go") or is_test_path("src/latest.ts"))

    def test_outcomes(self):
        self.assertEqual(signature(bash(1, "ls /app")).outcome.kind, "ok")
        self.assertEqual(signature(bash(1, "go build ./...", "x.go:1: undefined", code=1)).outcome.kind, "error")
        timed_out = step(1, "bash", {"command": "go test ./..."},
                         "...\n[command timed out after 120s and was killed; use a larger timeout (max 600)]", True)
        self.assertEqual(signature(timed_out).outcome.kind, "timeout")
        ok = signature(bash(1, "pytest a/test_x.py", PYTEST_OK)).outcome
        self.assertEqual((ok.kind, ok.passed, ok.failed), ("tests-pass", 5, 0))
        # the exit code is tail's, but the output shows failures
        bad = signature(bash(1, "pytest a/test_x.py 2>&1 | tail -5", PYTEST_BAD, code=0)).outcome
        self.assertEqual((bad.kind, bad.passed, bad.failed, bad.bad), ("tests-fail", 3, 2, True))
        self.assertEqual(signature(bash(1, "pytest a/test_x.py", "ImportError", code=2)).outcome.kind, "error")
        # counts are parsed for test commands only
        self.assertEqual(signature(bash(1, "cat log.txt", PYTEST_BAD)).outcome.kind, "ok")

    def test_test_count_formats(self):
        self.assertEqual(parse_test_counts(PYTEST_BAD), (3, 2))
        self.assertEqual(parse_test_counts("== 1 failed, 4 passed, 2 errors in 1.0s =="), (4, 3))
        self.assertEqual(parse_test_counts("Tests:       1 failed, 5 passed, 6 total"), (5, 1))
        self.assertEqual(parse_test_counts("Tests:       6 passed, 6 total"), (6, 0))
        self.assertEqual(parse_test_counts("--- PASS: TestA (0.00s)\n--- FAIL: TestB (0.00s)\nFAIL\nFAIL\tpkg\t0.1s"), (1, 1))
        self.assertEqual(parse_test_counts("ok  \tpkg/a\t0.2s\nok  \tpkg/b\t(cached)\nFAIL\tpkg/c [build failed]"), (2, 1))
        self.assertEqual(parse_test_counts("Ran 3 tests in 0.1s\n\nFAILED (failures=1, errors=1)"), (1, 2))
        self.assertEqual(parse_test_counts("Ran 3 tests in 0.1s\n\nOK"), (3, 0))
        self.assertEqual(parse_test_counts("  4 passing (20ms)\n  1 failing"), (4, 1))
        self.assertEqual(parse_test_counts("test result: ok. 7 passed; 0 failed; 0 ignored"), (7, 0))
        self.assertEqual(parse_test_counts("nothing to see"), (None, None))

    def test_phase_markers(self):
        t = trace([read(0, "/app/a.go"), done(0), read(0, "/app/a.go", attempt=1, tier="expert"),
                   bash(0, "go test ./...", attempt=1, tier="expert")],
                  reasons=["done", "max_iterations"], stops=[2, 4])
        got = [(m.kind, m.step, m.detail) for m in markers(t)]
        self.assertEqual(got, [("attempt_end", 2, "attempt 0"), ("stop", 2, "done"),
                               ("tier_change", 3, "standard -> expert"), ("attempt_end", 4, "attempt 1"),
                               ("stop", 4, "max_iterations")])
        self.assertEqual(stop_reason_by_attempt(t), {0: "done", 1: "max_iterations"})

    def test_stop_reasons_without_positions(self):
        steps = trace([read(0, "/app/a.go"), read(0, "/app/b.go", attempt=1)]).steps
        plain = Trace(steps=steps, stop_reasons=["time_limit", "done"])     # one run_end per attempt: unambiguous
        self.assertEqual(stop_reason_by_attempt(plain), {0: "time_limit", 1: "done"})
        unclear = Trace(steps=steps, stop_reasons=["done"])                 # which attempt? not guessed
        self.assertEqual(stop_reason_by_attempt(unclear), {})


# --------------------------------------------------------------------------- alignment

def sigs(*steps):
    return signatures(trace(list(steps)))


class AlignTests(unittest.TestCase):
    def check_structure(self, al, n_pass, n_fail):
        self.assertEqual([c.p for c in al.columns if c.p is not None], list(range(1, n_pass + 1)))
        self.assertEqual([c.f for c in al.columns if c.f is not None], list(range(1, n_fail + 1)))
        for c in al.columns:
            self.assertFalse(c.p is None and c.f is None)
            self.assertEqual(c.kind == ONLY, c.p is None or c.f is None)

    def test_pair_kinds(self):
        a, b, c, d = sigs(read(0, "/app/a.go"), bash(0, "cat /app/a.go"), read(0, "/app/b.go"), edit(0, "/app/a.go"))
        self.assertEqual(pair_kind(a, a), SAME)
        self.assertEqual(pair_kind(a, b), NEAR)                 # same category, same file, another tool
        self.assertEqual(pair_kind(a, c), DIFF)                 # same category, other file
        self.assertEqual(pair_kind(a, d), DIFF)                 # same file, other category
        self.assertTrue(targets_overlap(("scanner",), ("scanner/utils.go",)))
        self.assertTrue(targets_overlap((".",), ("scanner/utils.go",)))
        self.assertFalse(targets_overlap((".",), ("/work/scratch/t.py",)))
        self.assertFalse(targets_overlap(("scan",), ("scanner/utils.go",)))
        self.assertFalse(targets_overlap((), ()))

    def test_identical_runs(self):
        seq = [read(0, "/app/a.go"), edit(0, "/app/a.go"), bash(0, "go test ./a/"), done(0)]
        al = align(sigs(*seq), sigs(*seq))
        self.assertEqual([c.kind for c in al.columns], [SAME] * 4)
        self.assertEqual(al.score, 12)
        self.assertEqual(al.unmatched_failing(), [])

    def test_extra_steps_in_the_failing_run_become_gaps(self):
        p = sigs(read(0, "/app/a.go"), edit(0, "/app/a.go"), done(0))
        f = sigs(read(0, "/app/a.go"), read(0, "/app/zzz.go"), bash(0, "ls /work"), edit(0, "/app/a.go"), done(0))
        al = align(p, f)
        self.check_structure(al, 3, 5)
        self.assertEqual(al.score, 3 * 3 - 2)
        self.assertEqual(al.unmatched_failing(), [2, 3])
        self.assertEqual(al.partner(), {1: 1, 4: 2, 5: 3})
        self.assertEqual(al.counts(), {SAME: 3, NEAR: 0, DIFF: 0, "pass_only": 0, "fail_only": 2})

    def test_scores_follow_the_proposal(self):
        p = sigs(read(0, "/app/a.go"), read(0, "/app/b.go"))
        f = sigs(bash(0, "cat /app/a.go"), edit(0, "/app/c.go"))
        al = align(p, f)
        self.assertEqual([c.kind for c in al.columns], [NEAR, DIFF])       # +1, then -1 beats two gaps (-2)
        self.assertEqual(al.score, 0)
        self.assertEqual(al.unmatched_failing(), [2])                       # a mismatch counts as unmatched

    def test_empty_runs(self):
        s = sigs(read(0, "/app/a.go"), done(0))
        self.assertEqual([(c.p, c.f) for c in align(s, []).columns], [(1, None), (2, None)])
        self.assertEqual([(c.p, c.f) for c in align([], s).columns], [(None, 1), (None, 2)])
        self.assertEqual(align([], []).columns, [])

    def test_score_is_optimal_and_stable(self):
        rng = random.Random(7)
        pool = [read(0, "/app/a.go"), read(0, "/app/b.go"), bash(0, "cat /app/a.go"), edit(0, "/app/a.go"),
                bash(0, "go test ./a/"), bash(0, "go build ./a/"), done(0), bash(0, "git status")]
        value = {SAME: 3, NEAR: 1, DIFF: -1, ONLY: -1}
        for _ in range(60):
            p = sigs(*[rng.choice(pool) for _ in range(rng.randint(0, 6))])
            f = sigs(*[rng.choice(pool) for _ in range(rng.randint(0, 6))])

            @functools.lru_cache(maxsize=None)
            def best(i, j):
                if i == len(p) or j == len(f):
                    return -((len(p) - i) + (len(f) - j))
                return max(value[pair_kind(p[i], f[j])] + best(i + 1, j + 1), best(i + 1, j) - 1, best(i, j + 1) - 1)

            al = align(p, f)
            self.check_structure(al, len(p), len(f))
            self.assertEqual(al.score, best(0, 0))
            self.assertEqual(al.score, sum(value[c.kind] for c in al.columns))
            self.assertEqual(al.columns, align(p, f).columns)

    def test_text_diff_has_the_same_structure(self):
        p = trace([read(0, "/app/a.go"), edit(0, "/app/a.go"), done(0)])
        f = trace([read(0, "/app/a.go"), bash(0, "cat /app/a.go"), edit(0, "/app/a.go"), done(0)])
        al = text_diff(p.steps, f.steps)
        self.check_structure(al, 3, 4)
        self.assertEqual(al.method, "textdiff")
        self.assertEqual(al.unmatched_failing(), [2])
        self.assertTrue(all(c.kind in (SAME, ONLY) for c in al.columns))
        # raw text only: the same file read with another line range no longer matches
        q = trace([step(0, "read_file", {"path": "/app/a.go", "start_line": 5})])
        self.assertEqual(text_diff(p.steps[:1], q.steps).unmatched_failing(), [1])
        self.assertEqual(align(signatures(trace(p.steps[:1])), signatures(q)).unmatched_failing(), [])


# --------------------------------------------------------------------------- candidates

class PatchTests(unittest.TestCase):
    def test_patch_files(self):
        text = patch(("a.go", "x"), ("dir/b c.py", "y")) + "diff --git a/n.txt b/n.txt\nnew file mode 100644\n"
        got = patch_files(text)
        self.assertEqual(sorted(got), ["a.go", "dir/b c.py", "n.txt"])
        self.assertEqual(got["a.go"], ("+x",))
        self.assertEqual(patch_files(""), {})
        inside = "diff --git a/q.sql b/q.sql\n--- a/q.sql\n+++ b/q.sql\n@@ -1 +1 @@\n--- a removed comment\n+++ an added line\n"
        self.assertEqual(patch_files(inside)["q.sql"], ("--- a removed comment", "+++ an added line"))

    def test_compare(self):
        d = compare_patches(patch(("same.go", "s"), ("both.go", "p"), ("ponly.go", "x")),
                            patch(("same.go", "s"), ("both.go", "f"), ("fonly.go", "x")))
        self.assertEqual((d.pass_only, d.fail_only, d.both_differ, d.both_same),
                         (("ponly.go",), ("fonly.go",), ("both.go",), ("same.go",)))
        self.assertEqual(d.differing, frozenset({"ponly.go", "fonly.go", "both.go"}))
        self.assertEqual(compare_patches(patch(("a.go", "x")), "").pass_only, ("a.go",))


class CandidateTests(unittest.TestCase):
    def setup(self, p_steps, f_steps, pass_patch="", fail_patch="", **kw):
        p, f = trace(p_steps, **kw.get("p", {})), trace(f_steps, **kw.get("f", {}))
        sp, sf = signatures(p), signatures(f)
        return p, f, sp, sf, align(sp, sf), compare_patches(pass_patch, fail_patch)

    def kinds(self, cands):
        return [(c.step, c.kind) for c in cands]

    def test_edit_to_a_file_only_the_failing_patch_changes(self):
        _, _, sp, sf, al, pd = self.setup(
            [read(0, "/app/a.go"), edit(0, "/app/a.go")],
            [read(0, "/app/a.go"), edit(0, "/app/a.go"), read(0, "/app/z.go"), edit(0, "/app/z.go"), edit(0, "/app/z.go")],
            patch(("a.go", "x")), patch(("a.go", "x"), ("z.go", "y")))
        got = file_state_candidates(sp, sf, al, pd)
        self.assertEqual(self.kinds(got), [(4, "edit_fail_only")])          # the first edit, once
        self.assertEqual(got[0].files, ("z.go",))
        self.assertIn("z.go", got[0].reason)

    def test_file_only_the_passing_patch_changes_and_the_failing_run_never_edits(self):
        _, _, sp, sf, al, pd = self.setup(
            [read(0, "/app/a.go"), edit(0, "/app/a.go"), edit(0, "/app/b.go"), bash(0, "go test ./..."), done(0)],
            [read(0, "/app/a.go"), edit(0, "/app/a.go"), bash(0, "go test ./..."), done(0)],
            patch(("a.go", "x"), ("b.go", "y")), patch(("a.go", "x")))
        got = file_state_candidates(sp, sf, al, pd)
        # the passing run edits b.go between the edit of a.go and the test run: failing step 3 is that place
        self.assertEqual(self.kinds(got), [(3, "edit_pass_only")])
        self.assertIn("its step 3", got[0].reason)

    def test_file_only_the_passing_patch_changes_after_the_failing_run_has_ended(self):
        _, _, sp, sf, al, pd = self.setup([read(0, "/app/a.go"), edit(0, "/app/b.go")], [read(0, "/app/a.go")],
                                          patch(("b.go", "y")), "")
        self.assertEqual(self.kinds(file_state_candidates(sp, sf, al, pd)), [(1, "edit_pass_only")])

    def test_failing_run_edits_a_file_but_its_patch_does_not_change_it(self):
        _, _, sp, sf, al, pd = self.setup(
            [edit(0, "/app/b.go")],
            [edit(0, "/app/b.go"), read(0, "/app/b.go"), edit(0, "/app/b.go"), bash(0, "git checkout -- b.go")],
            patch(("b.go", "y")), "")
        self.assertEqual(self.kinds(file_state_candidates(sp, sf, al, pd)), [(3, "edit_pass_only")])   # the last edit

    def test_file_both_patches_change_differently(self):
        _, _, sp, sf, al, pd = self.setup([edit(0, "/app/a.go")], [read(0, "/app/a.go"), edit(0, "/app/a.go")],
                                          patch(("a.go", "right")), patch(("a.go", "wrong")))
        self.assertEqual(self.kinds(file_state_candidates(sp, sf, al, pd)), [(2, "edit_differs")])
        same = self.setup([edit(0, "/app/a.go")], [edit(0, "/app/a.go")], patch(("a.go", "x")), patch(("a.go", "x")))
        self.assertEqual(file_state_candidates(*same[2:]), [])

    def test_shell_writes_count_as_edits(self):
        _, _, sp, sf, al, pd = self.setup([], [bash(0, "cat > /app/z.go << 'EOF'\npackage z\nEOF")], "", patch(("z.go", "y")))
        self.assertEqual(self.kinds(file_state_candidates(sp, sf, al, pd)), [(1, "edit_fail_only")])

    def test_same_action_different_outcome(self):
        cmd = "cd /app && pytest pkg/tests/test_x.py -q"
        _, _, sp, sf, al, _ = self.setup(
            [edit(0, "/app/a.py"), bash(0, cmd, PYTEST_OK), edit(0, "/app/b.py")],
            [edit(0, "/app/a.py"), bash(0, cmd, PYTEST_BAD, code=1), edit(0, "/app/b.py", error=True)])
        got = outcome_candidates(sp, sf, al)
        self.assertEqual(self.kinds(got), [(2, "outcome_worse"), (3, "outcome_worse")])
        self.assertIn("2 failing", got[0].reason)
        self.assertIn("its step 2", got[0].reason)
        self.assertEqual(got[0].files, ("pkg/tests/test_x.py",))

    def test_outcomes_that_do_not_count(self):
        cmd = "cd /app && pytest pkg/tests/test_x.py -q"
        # both pass (one output was cut), both fail the same way, and the passing run being the worse one
        _, _, sp, sf, al, _ = self.setup(
            [bash(0, cmd, PYTEST_OK), bash(0, "go build ./a/", "err", code=1), bash(0, "go vet ./a/", "err", code=1)],
            [bash(0, cmd, ""), bash(0, "go build ./a/", "err", code=1), bash(0, "go vet ./a/")])
        self.assertEqual(self.kinds(outcome_candidates(sp, sf, al)), [(3, "outcome_differs")])
        # a different action that happens to be aligned is not "the same action"
        _, _, sp, sf, al, _ = self.setup([bash(0, "go build ./a/")], [bash(0, "go vet ./a/", "err", code=1)])
        self.assertEqual(outcome_candidates(sp, sf, al), [])

    def test_unmatched_stretches(self):
        common = [read(0, "/app/a.go"), edit(0, "/app/a.go")]
        wander = [read(0, f"/app/other/w{i}.go") for i in range(6)]
        later = [bash(0, f"ls /app/x{i}") for i in range(5)]
        short = [read(0, "/app/other/s1.go"), read(0, "/app/other/s2.go")]
        f_steps = common[:1] + wander + common[1:] + short + [done(0)] + later
        _, _, sp, sf, al, _ = self.setup(common + [done(0)], f_steps)
        self.assertEqual(unmatched_stretches(al, len(sf), 5), [(2, 7), (12, 16)])
        self.assertEqual(unmatched_stretches(al, len(sf), 2), [(2, 7), (9, 10), (12, 16)])
        self.assertEqual(unmatched_stretches(al, len(sf), 7), [])
        got = unmatched_candidates(sf, al, 5)
        self.assertEqual(self.kinds(got), [(2, "unmatched_first"), (12, "unmatched_later")])
        self.assertIn("steps 2-7", got[0].reason)
        self.assertEqual(got[0].files, tuple(f"other/w{i}.go" for i in range(5)))    # the first k steps only

    def test_budget(self):
        work = [read(0, "/app/a.go"), edit(0, "/app/a.go"), bash(0, "go test ./a/")]
        p, f, _, sf, _, _ = self.setup(work + [done(0)], work + [read(0, "/app/b.go")],
                                       p={"reasons": ["done"]}, f={"reasons": ["max_iterations"]})
        got = phase_candidates(p, f, sf, Config())
        self.assertEqual(self.kinds(got), [(4, "budget")])
        self.assertIn("max_iterations", got[0].reason)
        self.assertIn("ends on done", got[0].reason)
        # both runs ran out in that attempt: not a difference between them
        p, f, _, sf, _, _ = self.setup(work, work, p={"reasons": ["time_limit"]}, f={"reasons": ["max_iterations"]})
        self.assertEqual(phase_candidates(p, f, sf, Config()), [])
        # a second attempt that the passing run never needed
        f_steps = work + [done(0)] + [read(0, "/app/q.go", attempt=1), edit(0, "/app/q.go", attempt=1)]
        p, f, _, sf, _, _ = self.setup(work + [done(0)], f_steps, p={"reasons": ["done"]},
                                       f={"reasons": ["done", "run_time_limit"], "stops": [4, 6]})
        got = phase_candidates(p, f, sf, Config())
        self.assertEqual(self.kinds(got), [(6, "budget")])
        self.assertIn("logs no such stop", got[0].reason)

    def test_repeated_exploration_after_a_hand_off(self):
        first = [read(0, "/app/a.go"), read(0, "/app/b.go"), bash(0, "grep -n foo /app/c.go"), edit(0, "/app/a.go")]
        again = [read(0, "/app/a.go", tier="expert"), bash(0, "cat /app/b.go", tier="expert"),
                 read(0, "/app/c.go", tier="expert"), read(0, "/app/new.go", tier="expert")]
        p, f, _, sf, _, _ = self.setup(first, first + again)
        got = phase_candidates(p, f, sf, Config())
        self.assertEqual(self.kinds(got), [(5, "reexplore")])
        self.assertIn("standard to expert", got[0].reason)
        self.assertIn("3 of the next 4", got[0].reason)
        self.assertEqual(phase_candidates(p, f, sf, Config(reexplore_min=4)), [])
        # a new attempt is a hand-off too; a hand-off that moves on to new files is not flagged
        retry = [read(0, "/app/a.go", attempt=1), read(0, "/app/b.go", attempt=1), read(0, "/app/c.go", attempt=1)]
        p, f, _, sf, _, _ = self.setup(first, first + retry)
        self.assertEqual(self.kinds(phase_candidates(p, f, sf, Config())), [(5, "reexplore")])
        fresh = [read(0, f"/app/n{i}.go", tier="expert") for i in range(4)]
        p, f, _, sf, _, _ = self.setup(first, first + fresh)
        self.assertEqual(phase_candidates(p, f, sf, Config()), [])


# --------------------------------------------------------------------------- ranking

class RankTests(unittest.TestCase):
    def test_type_weight_then_step(self):
        cands = [Candidate(40, "unmatched_first", "u"), Candidate(10, "budget", "b"), Candidate(20, "outcome_worse", "o"),
                 Candidate(30, "edit_pass_only", "e", ("a.go",))]
        got = rank(cands, frozenset(), Config())
        self.assertEqual([r.step for r in got], [30, 20, 10, 40])           # 3.5, 2.5, then 2.0 twice: earlier first
        self.assertEqual([r.score for r in got], [3.5, 2.5, 2.0, 2.0])
        self.assertEqual(got, rank(list(reversed(cands)), frozenset(), Config()))       # input order is irrelevant

    def test_patch_bonus(self):
        cands = [Candidate(10, "outcome_worse", "o", ("pkg/x.go",)), Candidate(20, "unmatched_first", "u", ("a.go",))]
        got = rank(cands, frozenset({"a.go"}), Config())
        self.assertEqual([(r.step, r.score, r.bonus) for r in got], [(20, 3.5, True), (10, 2.5, False)])
        off = rank(cands, frozenset({"a.go"}), Config().without("file_state"))
        self.assertEqual([(r.step, r.bonus) for r in off], [(10, False), (20, False)])

    def test_test_files_weigh_less(self):
        cands = [Candidate(10, "edit_fail_only", "t", ("pkg/x_test.go",)), Candidate(20, "edit_fail_only", "s", ("pkg/x.go",))]
        got = rank(cands, frozenset(), Config())
        self.assertEqual([(r.step, r.score) for r in got], [(20, 3.0), (10, 1.5)])

    def test_near_steps_are_merged(self):
        cands = [Candidate(10, "outcome_worse", "best"), Candidate(11, "unmatched_first", "near"),
                 Candidate(12, "budget", "near too"), Candidate(13, "reexplore", "far enough"),
                 Candidate(10, "unmatched_later", "same step")]
        got = rank(cands, frozenset(), Config())
        self.assertEqual([r.step for r in got], [10, 13])
        self.assertEqual(got[0].reason, "best")
        self.assertEqual(got[0].kinds, ("outcome_worse", "unmatched_later", "unmatched_first", "budget"))
        self.assertEqual([r.step for r in rank(cands, frozenset(), Config(min_gap=1))], [10, 13, 11, 12])
        for a in got:
            for b in got:
                self.assertTrue(a is b or abs(a.step - b.step) >= 3)

    def test_rules(self):
        cands = [Candidate(30, "edit_pass_only", "e"), Candidate(10, "budget", "b"), Candidate(10, "unmatched_first", "u")]
        self.assertEqual([(r.step, r.score) for r in rank(cands, frozenset(), Config(rule="max"))], [(30, 3.5), (10, 2.0)])
        self.assertEqual([(r.step, r.score) for r in rank(cands, frozenset(), Config(rule="sum"))], [(10, 4.0), (30, 3.5)])
        self.assertEqual([r.step for r in rank(cands, frozenset(), Config(rule="earliest"))], [10, 30])
        self.assertEqual(rank([], frozenset(), Config()), [])

    def test_config(self):
        self.assertEqual(set(DEFAULT_WEIGHTS), set(GROUP))
        self.assertEqual(set(GROUP.values()), set(SIGNALS))
        cfg = Config(k=7, weights={"budget": 9.0}, signals=("actions", "phase"), rule="sum")
        import json
        back = Config.from_dict(json.loads(cfg.to_json()))
        self.assertEqual((back.k, back.signals, back.rule, back.weight("budget")), (7, ("actions", "phase"), "sum", 9.0))
        self.assertEqual(back.weight("reexplore"), DEFAULT_WEIGHTS["reexplore"])    # missing weights keep the default
        self.assertEqual(Config().without("phase", "outcomes").signals, ("actions", "file_state"))
        for bad in ({"signals": ("vibes",)}, {"method": "magic"}, {"rule": "best"}, {"weights": {"nope": 1.0}}):
            with self.assertRaises(ValueError):
                Config(**bad)


class DiagnoseTests(unittest.TestCase):
    """The whole path on one synthetic pair: the failing run wanders, edits the wrong file and runs out of turns."""
    def build(self):
        test = "cd /app && go test ./scanner/ 2>&1 | tail -20"
        p = trace([read(0, "/app/scanner/utils.go"), read(0, "/app/scanner/redhat.go"), edit(0, "/app/scanner/utils.go"),
                   edit(0, "/app/scanner/redhat.go"), bash(0, test, "ok  \tx/scanner\t0.2s"), done(0)], reasons=["done"])
        wander = [read(0, f"/app/models/m{i}.go") for i in range(6)]
        f = trace([read(0, "/app/scanner/utils.go")] + wander +
                  [edit(0, "/app/models/m1.go"), edit(0, "/app/scanner/utils.go"),
                   bash(0, test, "--- FAIL: TestKernel (0.00s)\nFAIL\tx/scanner\t0.2s")], reasons=["max_iterations"])
        return p, f, patch(("scanner/utils.go", "x"), ("scanner/redhat.go", "y")), patch(("scanner/utils.go", "x"), ("models/m1.go", "z"))

    def test_all_four_kinds_and_determinism(self):
        p, f, pp, fp = self.build()
        d = diagnose(p, f, pp, fp)
        kinds = {c.kind for c in d.candidates}
        self.assertEqual(kinds, {"edit_fail_only", "edit_pass_only", "outcome_worse", "unmatched_first", "budget"})
        self.assertTrue(all(1 <= c.step <= len(f.steps) and c.reason and "\n" not in c.reason for c in d.candidates))
        self.assertEqual([r.step for r in d.ranked], [10, 2])       # step 8 is within two steps of step 10: merged
        self.assertEqual(d.top(1)[0].kind, "edit_pass_only")        # scanner/redhat.go is never edited
        self.assertIn("edit_fail_only", d.top(1)[0].kinds)
        apart = diagnose(p, f, pp, fp, Config(min_gap=1))
        self.assertEqual([r.step for r in apart.top(3)], [10, 8, 2])
        again = diagnose(p, f, pp, fp)
        self.assertEqual((d.alignment.columns, d.candidates, d.ranked), (again.alignment.columns, again.candidates, again.ranked))

    def test_signal_groups_switch_off(self):
        p, f, pp, fp = self.build()
        for group in SIGNALS:
            d = diagnose(p, f, pp, fp, Config().without(group))
            self.assertTrue(d.candidates)
            self.assertFalse([c for c in d.candidates if GROUP[c.kind] == group], group)
        only = diagnose(p, f, pp, fp, Config(signals=("phase",)))
        self.assertEqual({c.kind for c in only.candidates}, {"budget"})
        self.assertEqual(diagnose(p, f, pp, fp, Config(signals=())).ranked, [])

    def test_text_diff_method(self):
        p, f, pp, fp = self.build()
        d = diagnose(p, f, pp, fp, Config(method="textdiff"))
        self.assertEqual(d.alignment.method, "textdiff")
        self.assertTrue(d.ranked)
        self.assertEqual(diagnose(p, p, pp, pp).ranked, [])           # a run against itself: nothing to report


if __name__ == "__main__":
    unittest.main()
