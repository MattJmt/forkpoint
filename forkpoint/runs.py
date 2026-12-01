"""Imported runs and the pass/fail pairs they contain.

Layout written by scripts/import_runs.py:

    data/runs/<suite>/<run>/run.json            task -> instance, final outcome, per-attempt gradings
    data/runs/<suite>/<run>/trace_<task>.jsonl.gz
    data/runs/<suite>/<run>/patch_<task>.diff   final patch (missing if the run wrote none)

Suites: "a3" (Assignment 3 local runs, the development set) and "a4" (Assignment 4 local
runs, the held-out set).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / "data"
RUNS = DATA / "runs"

DEV_SUITE = "a3"
HELDOUT_SUITE = "a4"


@dataclass
class TaskRun:
    suite: str
    run: str
    task: int
    instance: str
    outcome: str | None          # "PASS", "FAIL", or None when the task never finished
    failing: int | None          # hidden tests failing in the final grading
    total: int | None
    attempts: list[dict]         # [{"attempt", "failing", "total", "resolved"}]
    dir: Path

    @property
    def trace_path(self) -> Path:
        return self.dir / f"trace_{self.task}.jsonl.gz"

    @property
    def patch_path(self) -> Path | None:
        p = self.dir / f"patch_{self.task}.diff"
        return p if p.exists() else None

    @property
    def key(self) -> str:
        return f"{self.suite}-t{self.task}-{self.run}"


@dataclass
class Pair:
    passing: TaskRun
    failing: TaskRun

    @property
    def id(self) -> str:
        p, f = self.passing, self.failing
        return f"{p.suite}-t{p.task}-{p.run}-vs-{f.run}"

    @property
    def suite(self) -> str:
        return self.passing.suite

    @property
    def task(self) -> int:
        return self.passing.task


def load_runs(root: Path = RUNS, suite: str | None = None) -> list[TaskRun]:
    out = []
    for meta_path in sorted(root.glob("*/*/run.json")):
        meta = json.loads(meta_path.read_text())
        if suite and meta["suite"] != suite:
            continue
        for k, t in meta["tasks"].items():
            out.append(TaskRun(suite=meta["suite"], run=meta["run"], task=int(k), instance=t["instance"],
                               outcome=t.get("outcome"), failing=t.get("failing"), total=t.get("total"),
                               attempts=t.get("attempts", []), dir=meta_path.parent))
    return out


def all_pairs(suite: str | None = None, root: Path = RUNS) -> list[Pair]:
    """Every (passing run, failing run) combination of the same task, in a fixed order."""
    by_task: dict[tuple[str, int], list[TaskRun]] = {}
    for tr in load_runs(root, suite):
        if tr.trace_path.exists():
            by_task.setdefault((tr.suite, tr.task), []).append(tr)
    pairs = []
    for (_, _), trs in sorted(by_task.items()):
        passes = [t for t in trs if t.outcome == "PASS"]
        fails = [t for t in trs if t.outcome == "FAIL"]
        for f in sorted(fails, key=lambda t: t.run):
            for p in sorted(passes, key=lambda t: t.run):
                pairs.append(Pair(passing=p, failing=f))
    return pairs


def find_pair(pair_id: str) -> Pair:
    for p in all_pairs():
        if p.id == pair_id:
            return p
    raise SystemExit(f"unknown pair {pair_id!r}; list them with: python3 -m forkpoint pairs")


def find_taskrun(suite: str, task: int, run: str) -> TaskRun:
    for tr in load_runs(suite=suite):
        if tr.task == task and tr.run == run:
            return tr
    raise SystemExit(f"no imported run {suite}/{run} with task {task}")
