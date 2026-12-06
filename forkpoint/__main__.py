"""Forkpoint command line.

    python3 -m forkpoint pairs [--suite a3|a4]      list pass/fail pairs
    python3 -m forkpoint plan                        the development-set timed sessions and their progress
    python3 -m forkpoint show a3-t4-run1_v1 [--step N]
    python3 -m forkpoint session [PAIR] [--condition manual]   (no PAIR: the next unfinished planned pair)
    python3 -m forkpoint diff PAIR [--top 3]         rank the steps where the failing run went wrong
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
from collections import Counter

from .runs import DEV_SUITE, HELDOUT_SUITE, all_pairs, find_pair, find_taskrun
from .session import PAIR_A, PAIR_B, dev_plan, labels, run_session, sessions
from .trace import read_trace, render, render_step

FIT_CONFIG = Path(__file__).resolve().parent.parent / "results" / "fit" / "config.json"


def cmd_pairs(args) -> None:
    pairs = all_pairs(args.suite)
    if args.suite == HELDOUT_SUITE and not args.list:
        per_task = Counter(p.task for p in pairs)
        print(f"{len(pairs)} held-out pairs across {len(per_task)} tasks. They are sampled only after Forkpoint is "
              "frozen (docs/protocol.md); pass --list to print them anyway.")
        return
    for p in pairs:
        tag = " (pair A)" if p.id == PAIR_A else " (pair B)" if p.id == PAIR_B else ""
        print(f"{p.id}{tag}")
    fails = {p.failing.key for p in pairs}
    print(f"{len(pairs)} pairs, {len(fails)} distinct failing runs, {len({p.task for p in pairs})} tasks")


def cmd_plan(_args) -> None:
    done = {(s["suite"], s["task"], s["fail_run"]) for s in sessions()}
    labelled = labels()
    plan = dev_plan()
    print("Development set: one timed manual session per failing run, in this order.\n")
    for i, p in enumerate(plan, 1):
        s = "timed" if (p.suite, str(p.task), p.failing.run) in done else "-"
        lab = "labelled" if p.failing.key in labelled else "-"
        print(f"{i}. {p.id:<62} session: {s:<6} label: {lab}")
    left = sum((p.suite, str(p.task), p.failing.run) not in done for p in plan)
    print(f"\n{len(plan) - left}/{len(plan)} sessions done. Next: python3 -m forkpoint session")


def cmd_show(args) -> None:
    try:
        suite, task, run = args.trace.split("-", 2)
        tr = find_taskrun(suite, int(task.lstrip("t")), run)
    except ValueError:
        raise SystemExit("trace key looks like a3-t4-run1_v1")
    trace = read_trace(tr.trace_path)
    if args.step:
        if not 1 <= args.step <= len(trace.steps):
            raise SystemExit(f"step must be 1-{len(trace.steps)}")
        print(render_step(trace.steps[args.step - 1]))
    else:
        print(render(trace))


def cmd_session(args) -> None:
    if args.pair:
        pair = find_pair(args.pair)
    else:
        done = {(s["suite"], s["task"], s["fail_run"]) for s in sessions()}
        todo = [p for p in dev_plan() if (p.suite, str(p.task), p.failing.run) not in done]
        if not todo:
            raise SystemExit("every planned development session is done")
        pair = todo[0]
    run_session(pair, args.condition)


def cmd_diff(args) -> None:
    from .diffcmd import run        # imported here, so the other commands never load the ranking code
    run(args)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="forkpoint", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pairs", help="list pass/fail pairs")
    p.add_argument("--suite", default=DEV_SUITE, choices=[DEV_SUITE, HELDOUT_SUITE])
    p.add_argument("--list", action="store_true", help="print held-out pair ids too")
    p.set_defaults(fn=cmd_pairs)
    p = sub.add_parser("plan", help="development-set session plan and progress")
    p.set_defaults(fn=cmd_plan)
    p = sub.add_parser("show", help="numbered steps of one trace")
    p.add_argument("trace", help="suite-tTASK-run, e.g. a3-t4-run1_v1")
    p.add_argument("--step", type=int, help="print this step in full")
    p.set_defaults(fn=cmd_show)
    p = sub.add_parser("session", help="timed diagnosis of one pair")
    p.add_argument("pair", nargs="?", help="pair id (default: next planned development pair)")
    p.add_argument("--condition", default="manual")
    p.set_defaults(fn=cmd_session)
    p = sub.add_parser("diff", help="rank the steps where the failing run of a pair went wrong")
    p.add_argument("pair", help="pair id, as printed by `pairs`")
    p.add_argument("--top", type=int, default=3, help="how many steps to print (default 3)")
    p.add_argument("--all", action="store_true", help="print every ranked step")
    p.add_argument("--method", choices=["nw", "textdiff"], help="alignment (nw) or a plain diff of the tool calls")
    p.add_argument("--rule", choices=["max", "sum", "earliest"], help="ranking rule")
    p.add_argument("--without", metavar="GROUPS",
                   help="comma-separated signal groups to switch off: actions, outcomes, file_state, phase")
    p.add_argument("--config", default=str(FIT_CONFIG) if FIT_CONFIG.exists() else None,
                   help="weights and k as JSON (default: the frozen fit results/fit/config.json if it exists, else the proposal priors)")
    p.add_argument("--html", metavar="OUT.html", help="also write the side-by-side HTML view to this file")
    p.set_defaults(fn=cmd_diff)
    p = sub.add_parser("draw", help="seeded draw of the held-out accuracy and pilot pairs")
    p.add_argument("--seed", type=int, required=True, help="random seed; recorded in the output")
    p.add_argument("--tasks", type=int, default=12, help="tasks to draw (default 12)")
    p.add_argument("--force", action="store_true", help="overwrite an existing data/heldout_draw.csv")
    p.set_defaults(fn=lambda a: __import__("forkpoint.heldout", fromlist=["run"]).run(a))
    p = sub.add_parser("transplant", help="patch transplant: which differing file is causal")
    p.add_argument("pair", nargs="?", help="pair id, as printed by `pairs`")
    p.add_argument("--grade", action="store_true", help="grade each transplanted patch with the offline grader")
    p.add_argument("--controls", action="store_true", help="also grade the two original patches")
    p.add_argument("--summary", action="store_true", help="table over results/transplant/*/results.json")
    p.add_argument("--files", action="store_true", help="with --summary: list the files (blinding rules apply)")
    p.set_defaults(fn=lambda a: __import__("forkpoint.transplant", fromlist=["run"]).run(a))
    p = sub.add_parser("fit", help="fit the ranking weights and k on the development labels, then report")
    p.add_argument("--labels", help="labels CSV (default data/labels.csv)")
    p.add_argument("--out", help="output folder (default results/fit)")
    p.add_argument("--unit", choices=["pair", "run"], default="pair", help="score per pair (default) or per failing run")
    p.add_argument("--allow-partial", action="store_true", help="fit with fewer than 7 labelled failing runs")
    p.add_argument("--no-cv", action="store_true", help="skip the leave-one-run-out cross-validation")
    p.add_argument("--max-moves", type=int, metavar="N",
                   help="let at most N parameters differ from the priors (k and patch_bonus count one each); default unlimited")
    p.set_defaults(fn=lambda a: __import__("forkpoint.fit", fromlist=["run"]).run(a))
    p = sub.add_parser("score", help="score Forkpoint, ablations and model baselines against labels and transplants")
    p.add_argument("--suite", default=HELDOUT_SUITE, choices=[DEV_SUITE, HELDOUT_SUITE])
    p.add_argument("--config", help="fitted configuration (default results/fit/config.json; priors if missing)")
    p.add_argument("--labels", help="labels CSV (default by suite)")
    p.add_argument("--out", help="output folder (default results/score/<suite>)")
    p.add_argument("--role", choices=["accuracy", "pilot", "all"], default="accuracy", help="held-out pairs to score")
    p.add_argument("--primary", choices=["first", "majority", "any"], default="first",
                   help="how the three model samples make one answer per pair (default: the first sample)")
    p.add_argument("--all-partners", action="store_true",
                   help="also score Forkpoint on every other passing partner of each accuracy pair's failing run")
    p.set_defaults(fn=lambda a: __import__("forkpoint.score", fromlist=["run"]).run(a))
    p = sub.add_parser("relabel", help="append a new label for a failing run that already has one (post hoc, kept on record)")
    p.add_argument("pair", help="pair id, as printed by `pairs`")
    p.set_defaults(fn=lambda a: __import__("forkpoint.relabel", fromlist=["run"]).run(a))
    p = sub.add_parser("pilot", help="run the next timing-pilot session with its assigned condition and aids")
    p.add_argument("--status", action="store_true", help="only list the pilot sessions and their progress")
    p.set_defaults(fn=lambda a: __import__("forkpoint.pilot", fromlist=["run"]).run(a))
    args = ap.parse_args(argv)
    try:
        args.fn(args)
    except (KeyboardInterrupt, EOFError):
        print("\ninterrupted: nothing was saved for this session", file=sys.stderr)
        sys.exit(130)


if __name__ == "__main__":
    main()
