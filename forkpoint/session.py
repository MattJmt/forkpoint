"""Timed diagnosis sessions and hand labels.

A session is one timed diagnosis of one pass/fail pair under one condition. The timer runs from
the moment you press Enter until you have an answer: the decisive step in the failing run, plus
a cause. Each session appends one row to data/sessions.csv.

A label is the reference answer for one failing run (data/labels.csv). It is written after the
timed session, and you may take as long as you need to check it. The label belongs to the failing
run, not to the pair, so every pair that shares that failing run is scored against it.

The protocol is described in docs/protocol.md.
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import random
import shutil
import subprocess
import time
from pathlib import Path

from .runs import DATA, DEV_SUITE, REPO, Pair, TaskRun, all_pairs
from .trace import read_trace, render

SESSIONS = DATA / "sessions.csv"
LABELS = DATA / "labels.csv"                    # development (a3) labels
HELDOUT_LABELS = DATA / "labels_heldout.csv"    # held-out (a4) labels: never read before the freeze
WORK = REPO / "work"

CAUSES = ["wrong localization", "incomplete fix", "wrong fix", "tests misread or not run",
          "budget exhausted", "environment error", "hand-off failure"]
CONDITIONS = ["manual", "opus", "forkpoint", "langsmith", "langfuse", "docent"]

SESSION_FIELDS = ["pair", "suite", "task", "pass_run", "fail_run", "condition", "started_at", "ended_at",
                  "seconds", "step", "cause", "confidence", "note", "repo_rev"]
LABEL_FIELDS = ["fail_trace", "suite", "task", "fail_run", "step", "window_lo", "window_hi", "cause",
                "pass_run_seen", "labelled_at", "note"]

# The two pairs the proposal names for the week-1 test of existing trace tools (Section 3).
PAIR_A = "a3-t4-run2_v2-vs-run1_v1"
PAIR_B = "a3-t1-run3_v2_expert_retry-vs-run5_v3b_compacted_handoff"
PLAN_SEED = 2680


def _read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def _append_csv(path: Path, fields: list[str], row: dict) -> None:
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        if new:
            w.writeheader()
        w.writerow(row)


def labels_path(suite: str) -> Path:
    return LABELS if suite == DEV_SUITE else HELDOUT_LABELS


def labels(suite: str = DEV_SUITE) -> dict[str, dict]:
    return {r["fail_trace"]: r for r in _read_csv(labels_path(suite))}


def sessions() -> list[dict]:
    return _read_csv(SESSIONS)


def dev_plan() -> list[Pair]:
    """One timed pair per failing run in the development set, in a fixed random order.

    Pairs that share a failing run share its label, and diagnosing the same failing run twice
    would be faster the second time, so only the first diagnosis of each failing run is timed.
    The partner is pair A or B where the proposal names one, otherwise a seeded random pick.
    """
    rng = random.Random(PLAN_SEED)
    by_fail: dict[str, list[Pair]] = {}
    for p in all_pairs(DEV_SUITE):
        by_fail.setdefault(p.failing.key, []).append(p)
    chosen = []
    for key in sorted(by_fail):
        options = by_fail[key]
        named = [p for p in options if p.id in (PAIR_A, PAIR_B)]
        chosen.append(named[0] if named else rng.choice(options))
    rng.shuffle(chosen)
    return chosen


def repo_rev() -> str:
    try:
        rev = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"], capture_output=True,
                             text=True, timeout=5).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain", "forkpoint"],
                               capture_output=True, text=True, timeout=5).stdout.strip()
        return (rev or "no-git") + ("+dirty" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return "no-git"


def _grading_lines(tr: TaskRun) -> list[str]:
    lines = [f"  final: {tr.outcome}, {tr.failing}/{tr.total} hidden tests failing"]
    for a in tr.attempts:
        lines.append(f"  attempt {a['attempt']}: {a['failing']}/{a['total']} failing"
                     f"{' (resolved)' if a['resolved'] else ''}")
    return lines


def prepare_workdir(pair: Pair) -> Path:
    """Write the session's materials to work/<pair>/: raw traces, step listings, patches, gradings."""
    d = WORK / pair.id
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    for role, tr in (("pass", pair.passing), ("fail", pair.failing)):
        with gzip.open(tr.trace_path, "rb") as fi, open(d / f"{role}.jsonl", "wb") as fo:
            shutil.copyfileobj(fi, fo)
        (d / f"{role}.steps.txt").write_text(render(read_trace(tr.trace_path)) + "\n")
        if tr.patch_path:
            shutil.copyfile(tr.patch_path, d / f"{role}.patch")
    p, f = pair.passing, pair.failing
    info = [f"pair {pair.id}", f"task {p.task}: {p.instance}", "",
            f"PASSING run {p.run}", *_grading_lines(p), "",
            f"FAILING run {f.run}", *_grading_lines(f), "",
            "Files: pass.jsonl / fail.jsonl (raw traces), pass.steps.txt / fail.steps.txt (numbered steps),",
            "pass.patch / fail.patch (final patches; missing if the run wrote none).",
            "Answer with a step number from fail.steps.txt and one cause:",
            *[f"  {i}. {c}" for i, c in enumerate(CAUSES, 1)]]
    (d / "README.txt").write_text("\n".join(info) + "\n")
    return d


def _ask(prompt: str, valid=None, cast=str, allow_blank=False):
    while True:
        raw = input(prompt).strip()
        if not raw and allow_blank:
            return None
        try:
            val = cast(raw)
        except ValueError:
            print("  not understood, try again")
            continue
        if valid is None or val in valid:
            return val
        print("  out of range, try again")


def run_session(pair: Pair, condition: str) -> None:
    if condition not in CONDITIONS:
        raise SystemExit(f"condition must be one of {CONDITIONS}")
    done_before = [s for s in sessions() if s["fail_run"] == pair.failing.run and s["task"] == str(pair.task)
                   and s["suite"] == pair.suite]
    if done_before:
        print(f"note: the failing run {pair.failing.key} was already diagnosed in {len(done_before)} session(s); "
              "this one will be recorded but it is not a fresh diagnosis.")
    n_fail = len(read_trace(pair.failing.trace_path).steps)
    d = prepare_workdir(pair)
    print((d / "README.txt").read_text())
    print(f"Materials: {d}")
    print(f"Condition: {condition}. Open the materials now if you like; the timer has not started.")
    input("Press Enter to START the timer... ")
    t0, started = time.monotonic(), dt.datetime.now().astimezone()
    print(f"Timer started at {started:%H:%M:%S}.")
    input("Press Enter as soon as you have your answer (decisive step + cause)... ")
    seconds = round(time.monotonic() - t0, 1)
    ended = dt.datetime.now().astimezone()
    print(f"Stopped: {seconds / 60:.1f} min.")
    step = _ask(f"Decisive step in the FAILING run (1-{n_fail}): ", range(1, n_fail + 1), int)
    for i, c in enumerate(CAUSES, 1):
        print(f"  {i}. {c}")
    cause = CAUSES[_ask("Cause number: ", range(1, len(CAUSES) + 1), int) - 1]
    confidence = _ask("Confidence (1 = guess, 2 = likely, 3 = sure): ", {1, 2, 3}, int)
    note = input("One-line reason (optional): ").strip()
    _append_csv(SESSIONS, SESSION_FIELDS, {
        "pair": pair.id, "suite": pair.suite, "task": pair.task, "pass_run": pair.passing.run,
        "fail_run": pair.failing.run, "condition": condition, "started_at": started.isoformat(timespec="seconds"),
        "ended_at": ended.isoformat(timespec="seconds"), "seconds": seconds, "step": step, "cause": cause,
        "confidence": confidence, "note": note, "repo_rev": repo_rev()})
    print(f"Session saved to {SESSIONS}.")
    if pair.failing.key in labels(pair.suite):
        print("This failing run already has a label; it was not changed.")
        return
    print("\nNow the LABEL (untimed). Take as long as you need to check the answer.")
    choice = _ask("Save the label as [s]ame as your answer, [e]dit it, or [k] skip for now? ", {"s", "e", "k"})
    if choice == "k":
        return
    if choice == "e":
        step = _ask(f"Label step (1-{n_fail}): ", range(1, n_fail + 1), int)
        for i, c in enumerate(CAUSES, 1):
            print(f"  {i}. {c}")
        cause = CAUSES[_ask("Label cause number: ", range(1, len(CAUSES) + 1), int) - 1]
        note = input("Label note (optional): ").strip() or note
    save_label(pair, step, cause, note, n_fail)


def save_label(pair: Pair, step: int, cause: str, note: str, n_fail: int) -> None:
    path = labels_path(pair.suite)
    _append_csv(path, LABEL_FIELDS, {
        "fail_trace": pair.failing.key, "suite": pair.suite, "task": pair.task, "fail_run": pair.failing.run,
        "step": step, "window_lo": max(1, step - 2), "window_hi": min(n_fail, step + 2), "cause": cause,
        "pass_run_seen": pair.passing.run, "labelled_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "note": note})
    print(f"Label saved to {path} (window {max(1, step - 2)}-{min(n_fail, step + 2)}).")
