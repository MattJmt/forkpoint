"""Patch transplant: label-free ground truth at file level (docs/protocol.md, "Patch transplant").

For a pair, list the files where the two final patches differ. For each such file F, build the
failing patch with its changes to F replaced by the passing patch's changes to F (or removed, when
the passing patch leaves F alone), and grade it with the course's offline grader. F is causal if the
transplanted patch resolves the task.

Patches are handled as text, one `diff --git` block per file, spliced verbatim. `validate_patch`
checks the structure of the result (headers present, hunk line counts consistent).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .candidates import compare_patches
from .runs import DEV_SUITE, REPO, Pair, TaskRun

RESULTS = REPO / "results" / "transplant"
COURSE = Path(os.environ.get("FORKPOINT_COURSE_DIR", Path.home() / "COMPSCI-2680"))
GRADER = {"a3": COURSE / "assignment3/starter_code/evaluation_scripts/evaluate_one.sh",
          "a4": COURSE / "assignment4/starter_code/evaluation_scripts/evaluate_one.sh"}
DEFAULT_GRADE_TIMEOUT = 1800          # seconds per grade, unless A3_EVAL_TIMEOUT is set
PAIR_BUDGET = 90 * 60                 # seconds per pair, all grades together


# --------------------------------------------------------------------------- patch text

@dataclass
class Block:
    path: str                 # the file, as in `diff --git a/<path> b/<path>`
    lines: list[str]          # the block's lines, verbatim, header included, no trailing newline

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


@dataclass
class Patch:
    preamble: list[str]       # lines before the first `diff --git` (kept verbatim)
    blocks: list[Block]

    def text(self) -> str:
        head = "\n".join(self.preamble) + "\n" if self.preamble else ""
        return head + "".join(b.text() for b in self.blocks)

    def for_file(self, path: str) -> list[Block]:
        return [b for b in self.blocks if b.path == path]


def block_path(diff_line: str) -> str:
    rest = diff_line[len("diff --git "):]
    cut = rest.rfind(" b/")
    return rest[cut + 3:] if cut >= 0 else rest.split()[-1]


def parse_patch(text: str) -> Patch:
    preamble: list[str] = []
    blocks: list[Block] = []
    cur: Block | None = None
    for line in (text or "").splitlines():
        if line.startswith("diff --git "):
            cur = Block(block_path(line), [line])
            blocks.append(cur)
        elif cur is None:
            preamble.append(line)
        else:
            cur.lines.append(line)
    while preamble and not preamble[-1].strip():
        preamble.pop()
    return Patch(preamble, blocks)


_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def validate_block(b: Block) -> list[str]:
    """Structural problems of one file block; an empty list means it looks well formed."""
    problems: list[str] = []
    header_only = any(l.startswith(("Binary files", "GIT binary patch")) for l in b.lines)
    hunks = [i for i, l in enumerate(b.lines) if l.startswith("@@")]
    has_minus = any(l.startswith("--- ") for l in b.lines[: hunks[0] if hunks else len(b.lines)])
    has_plus = any(l.startswith("+++ ") for l in b.lines[: hunks[0] if hunks else len(b.lines)])
    mode_only = any(l.startswith(("old mode", "new mode", "rename from", "deleted file mode")) for l in b.lines)
    if not hunks and not header_only and not mode_only:
        problems.append(f"{b.path}: no hunk")
    if hunks and not (has_minus and has_plus):
        problems.append(f"{b.path}: missing ---/+++ header")
    for n, i in enumerate(hunks):
        m = _HUNK.match(b.lines[i])
        if not m:
            problems.append(f"{b.path}: malformed hunk header {b.lines[i]!r}")
            continue
        old_n = int(m.group(2)) if m.group(2) is not None else 1
        new_n = int(m.group(4)) if m.group(4) is not None else 1
        end = hunks[n + 1] if n + 1 < len(hunks) else len(b.lines)
        old = new = 0
        for l in b.lines[i + 1:end]:
            if l.startswith("\\"):
                continue
            if l.startswith("-"):
                old += 1
            elif l.startswith("+"):
                new += 1
            elif l.startswith(" ") or l == "":
                old += 1
                new += 1
            else:
                problems.append(f"{b.path}: unexpected line in hunk: {l[:60]!r}")
                break
        if (old, new) != (old_n, new_n):
            problems.append(f"{b.path}: hunk {n + 1} says -{old_n} +{new_n} lines, has -{old} +{new}")
    return problems


def validate_patch(text: str) -> list[str]:
    p = parse_patch(text)
    out: list[str] = []
    for b in p.blocks:
        out += validate_block(b)
    return out


def transplant(fail_patch: str, pass_patch: str, path: str) -> str:
    """The failing patch with its changes to `path` replaced by the passing patch's changes to it."""
    f, p = parse_patch(fail_patch), parse_patch(pass_patch)
    donor = p.for_file(path)
    blocks: list[Block] = []
    placed = False
    for b in f.blocks:
        if b.path != path:
            blocks.append(b)
        elif not placed:
            blocks.extend(donor)
            placed = True
    if not placed and donor:
        blocks.extend(donor)
    return Patch(f.preamble, blocks).text()


def safe_name(path: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", path.replace("/", "__"))


# --------------------------------------------------------------------------- grading

@dataclass
class Grade:
    resolved: int | None          # 1, 0, or None on error/timeout/skip
    status: str                   # "graded", "error", "timeout", "skipped", "no patch"
    seconds: float
    note: str = ""
    out_dir: str = ""


def grade_timeout() -> int:
    env = os.environ.get("A3_EVAL_TIMEOUT")
    return int(env) if env else DEFAULT_GRADE_TIMEOUT


def grade(suite: str, task: int, patch_path: Path, out_dir: Path) -> Grade:
    script = GRADER.get(suite)
    if not script or not script.exists():
        return Grade(None, "error", 0.0, f"no grader for suite {suite} at {script}")
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    timeout = grade_timeout()
    env = {**os.environ, "A3_EVAL_TIMEOUT": str(timeout)}
    t0 = time.monotonic()
    try:
        proc = subprocess.run(["bash", str(script), str(task), str(patch_path), str(out_dir)],
                              capture_output=True, text=True, env=env, timeout=timeout + 120,
                              cwd=str(script.parent.parent))
    except subprocess.TimeoutExpired:
        return Grade(None, "timeout", round(time.monotonic() - t0, 1), "grader did not return", str(out_dir))
    seconds = round(time.monotonic() - t0, 1)
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-6:]
    note = " | ".join(tail)
    if proc.returncode == 2:
        return Grade(None, "error", seconds, note, str(out_dir))
    if (out_dir / "TIMEOUT").exists():
        return Grade(0, "timeout", seconds, note, str(out_dir))
    verdict = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
    if verdict in ("0", "1"):
        return Grade(int(verdict), "graded", seconds, note, str(out_dir))
    return Grade(None, "error", seconds, f"unexpected grader output: {note}", str(out_dir))


# --------------------------------------------------------------------------- one pair

@dataclass
class FileResult:
    file: str
    kind: str                     # pass_only | fail_only | both_differ
    patch: str                    # the transplanted patch's file name
    donor: str                    # "passing patch" or "removed"
    problems: list[str]
    grade: Grade | None = None


@dataclass
class PairResult:
    pair: str
    suite: str
    task: int
    instance: str
    pass_run: str
    fail_run: str
    created_at: str
    repo_rev: str
    grade_timeout: int
    files: list[FileResult]
    both_same: list[str]
    controls: dict = field(default_factory=dict)
    controls_agree: bool | None = None
    note: str = ""
    seconds_total: float = 0.0

    @property
    def causal(self) -> list[str]:
        return [f.file for f in self.files if f.grade and f.grade.resolved == 1]


def _read(tr: TaskRun) -> str:
    return tr.patch_path.read_text(errors="replace") if tr.patch_path else ""


def _repo_rev() -> str:
    try:
        return subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, timeout=5).stdout.strip() or "no-git"
    except (OSError, subprocess.SubprocessError):
        return "no-git"


def build(pair: Pair, out: Path | None = None) -> tuple[PairResult, Path]:
    """Write the transplanted patches and the manifest for one pair. No grading."""
    d = out or RESULTS / pair.id
    d.mkdir(parents=True, exist_ok=True)
    fail_text, pass_text = _read(pair.failing), _read(pair.passing)
    (d / "fail.patch").write_text(fail_text)
    (d / "pass.patch").write_text(pass_text)
    diff = compare_patches(pass_text, fail_text)
    files: list[FileResult] = []
    used: set[str] = set()
    for kind, names in (("pass_only", diff.pass_only), ("fail_only", diff.fail_only), ("both_differ", diff.both_differ)):
        for f in names:
            name = safe_name(f)
            while name + ".diff" in used:
                name += "_"
            used.add(name + ".diff")
            text = transplant(fail_text, pass_text, f)
            (d / f"{name}.diff").write_text(text)
            files.append(FileResult(f, kind, f"{name}.diff", "removed" if kind == "fail_only" else "passing patch",
                                    validate_patch(text)))
    files.sort(key=lambda r: r.file)
    res = PairResult(pair.id, pair.suite, pair.task, pair.failing.instance, pair.passing.run, pair.failing.run,
                     dt.datetime.now().astimezone().isoformat(timespec="seconds"), _repo_rev(), grade_timeout(),
                     files, list(diff.both_same))
    (d / "manifest.json").write_text(json.dumps({
        "pair": res.pair, "suite": res.suite, "task": res.task, "instance": res.instance,
        "pass_run": res.pass_run, "fail_run": res.fail_run, "created_at": res.created_at, "repo_rev": res.repo_rev,
        "files": {f.file: {"kind": f.kind, "patch": f.patch, "donor": f.donor, "problems": f.problems} for f in files},
        "both_same": res.both_same,
        "source_problems": {"fail.patch": validate_patch(fail_text), "pass.patch": validate_patch(pass_text)},
    }, indent=1))
    return res, d


def grade_pair(pair: Pair, controls: bool = False, out: Path | None = None, budget: int = PAIR_BUDGET) -> PairResult:
    res, d = build(pair, out)
    t0 = time.monotonic()

    def left() -> float:
        return budget - (time.monotonic() - t0)

    if controls:
        for role, expect, name in (("passing", 1, "pass.patch"), ("failing", 0, "fail.patch")):
            if left() <= 0:
                res.controls[role] = asdict(Grade(None, "skipped", 0.0, "pair time budget exhausted"))
                continue
            g = grade(pair.suite, pair.task, d / name, d / "grade" / f"control_{role}")
            res.controls[role] = {**asdict(g), "expected": expect}
        got = {r: c.get("resolved") for r, c in res.controls.items()}
        res.controls_agree = got.get("passing") == 1 and got.get("failing") == 0
        if not res.controls_agree:
            res.note = "grader disagrees with recorded outcome"
    for f in res.files:
        if f.problems:
            f.grade = Grade(None, "skipped", 0.0, "malformed patch: " + "; ".join(f.problems))
            continue
        if left() <= 0:
            f.grade = Grade(None, "skipped", 0.0, "pair time budget exhausted")
            continue
        f.grade = grade(pair.suite, pair.task, d / f.patch, d / "grade" / Path(f.patch).stem)
    res.seconds_total = round(time.monotonic() - t0, 1)
    (d / "results.json").write_text(json.dumps(asdict(res), indent=1))
    return res


# --------------------------------------------------------------------------- summary

def load_results(root: Path = RESULTS) -> list[dict]:
    out = []
    for p in sorted(root.glob("*/results.json")):
        try:
            out.append(json.loads(p.read_text()))
        except json.JSONDecodeError:
            continue
    return out


def summary(results: list[dict], show_files: bool) -> str:
    lines = [f"{'pair':<62} {'files':>5} {'graded':>6} {'causal':>6} {'controls':<9} {'min':>6}"]
    for r in results:
        files = r["files"]
        graded = sum(1 for f in files if f.get("grade") and f["grade"]["status"] == "graded")
        causal = [f["file"] for f in files if f.get("grade") and f["grade"].get("resolved") == 1]
        ctl = {None: "-", True: "agree", False: "DISAGREE"}[r.get("controls_agree")]
        lines.append(f"{r['pair']:<62} {len(files):>5} {graded:>6} {len(causal):>6} {ctl:<9} "
                     f"{r.get('seconds_total', 0) / 60:>6.1f}")
        if show_files:
            for f in files:
                g = f.get("grade") or {}
                mark = {1: "CAUSAL", 0: "not causal"}.get(g.get("resolved"), g.get("status", "not graded"))
                lines.append(f"    {mark:<11} {f['kind']:<11} {f['file']}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- command

def run(args) -> None:
    from .diffcmd import UNBLIND_ENV, _frozen, blind_guard
    from .runs import find_pair
    if args.summary:
        results = load_results()
        if not results:
            raise SystemExit(f"no results under {RESULTS}")
        unblind = os.environ.get(UNBLIND_ENV) == "1"
        print(summary(results, show_files=args.files and unblind))
        if args.files and not unblind:
            print(f"\n(file names not shown: set {UNBLIND_ENV}=1 once the protocol allows it)")
        return
    if not args.pair:
        raise SystemExit("give a pair id, or --summary")
    pair = find_pair(args.pair)
    if not args.grade:
        res, d = build(pair)
        print(f"{len(res.files)} transplanted patches written to {d} "
              f"({sum(1 for f in res.files if f.problems)} with structural problems); "
              f"{len(res.both_same)} files are changed identically by both patches.")
        for f in res.files:
            flag = "  PROBLEM: " + "; ".join(f.problems) if f.problems else ""
            print(f"  {f.kind:<11} {f.file}  -> {f.patch}{flag}")
        return
    if pair.suite != DEV_SUITE and not _frozen() and os.environ.get(UNBLIND_ENV) != "1":
        raise SystemExit("not graded: this is a held-out pair and the repository has no `frozen` tag yet "
                         "(docs/protocol.md, Freeze).")
    res = grade_pair(pair, controls=args.controls)
    d = RESULTS / pair.id
    graded = sum(1 for f in res.files if f.grade and f.grade.status == "graded")
    print(f"{graded} of {len(res.files)} transplanted patches graded in {res.seconds_total / 60:.1f} min; "
          f"results in {d / 'results.json'}.")
    if args.controls:
        print("controls: " + ("agree with the recorded outcomes" if res.controls_agree else res.note))
    try:
        blind_guard(pair)
    except SystemExit:
        print("(which files are causal is not shown: the protocol's blinding rules apply; "
              f"see `transplant --summary --files` with {UNBLIND_ENV}=1 later)")
        return
    for f in res.files:
        g = f.grade
        mark = {1: "CAUSAL", 0: "not causal"}.get(g.resolved if g else None, g.status if g else "not graded")
        print(f"  {mark:<11} {f.kind:<11} {f.file}")
