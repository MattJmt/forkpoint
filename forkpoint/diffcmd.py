"""The `diff` command: print the top-ranked steps of one pair, behind the blinding guard.

Kept apart from __main__.py and imported only when `diff` runs, so that nothing here can affect
the `session`, `plan` and `show` commands.
"""
from __future__ import annotations

import os
import subprocess
from dataclasses import replace

from .config import SIGNALS, Config
from .rank import diagnose_pair
from .runs import DEV_SUITE, REPO, Pair, find_pair
from .session import dev_plan, sessions

UNBLIND_ENV = "FORKPOINT_UNBLIND"


def _frozen() -> bool:
    try:
        out = subprocess.run(["git", "-C", str(REPO), "tag", "-l", "frozen"], capture_output=True, text=True,
                             timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return out.strip() == "frozen"


def blind_guard(pair: Pair) -> None:
    """Stop before printing output that docs/protocol.md says must not be seen yet.

    Development pairs: the manual sessions are the by-hand baseline and give the blind labels, so
    Forkpoint's ranking stays hidden until every planned session is recorded. Held-out pairs: no
    result is computed before the `frozen` tag exists. FORKPOINT_UNBLIND=1 overrides both.
    """
    if os.environ.get(UNBLIND_ENV) == "1":
        return
    if pair.suite == DEV_SUITE:
        done = {(s["suite"], s["task"], s["fail_run"]) for s in sessions()}
        plan = dev_plan()
        left = sum((p.suite, str(p.task), p.failing.run) not in done for p in plan)
        if left:
            raise SystemExit(
                f"not shown: {left} of the {len(plan)} development manual sessions are still open.\n"
                "The protocol times the by-hand diagnosis first, and the labels from those sessions must be\n"
                "written before any Forkpoint ranking for a development pair has been seen.\n"
                "Run `python3 -m forkpoint session` until `python3 -m forkpoint plan` shows all of them done.\n"
                f"(Set {UNBLIND_ENV}=1 to override, for example in automated runs whose output you do not read.)")
    elif not _frozen():
        raise SystemExit(
            "not shown: this is a held-out pair and the repository has no `frozen` tag yet.\n"
            "The protocol computes no held-out result before the freeze (docs/protocol.md, Freeze).\n"
            f"(Set {UNBLIND_ENV}=1 to override.)")


def config_from_args(args) -> Config:
    cfg = Config.load(args.config) if getattr(args, "config", None) else Config()
    if getattr(args, "method", None):
        cfg = replace(cfg, method=args.method)
    if getattr(args, "rule", None):
        cfg = replace(cfg, rule=args.rule)
    if getattr(args, "without", None):
        groups = [g.strip() for g in args.without.split(",") if g.strip()]
        unknown = sorted(set(groups) - set(SIGNALS))
        if unknown:
            raise SystemExit(f"unknown signal group(s) {', '.join(unknown)}; choose from {', '.join(SIGNALS)}")
        cfg = cfg.without(*groups)
    return cfg


def run(args) -> None:
    pair = find_pair(args.pair)
    blind_guard(pair)
    d = diagnose_pair(pair, config_from_args(args))
    n = d.alignment.counts()
    print(f"pair {pair.id}")
    print(f"passing run {pair.passing.run}: {len(d.passing)} steps    failing run {pair.failing.run}: "
          f"{len(d.failing)} steps")
    print(f"alignment ({d.alignment.method}): {n['match']} same, {n['similar']} similar, "
          f"{n['mismatch'] + n['fail_only']} failing steps without a counterpart, "
          f"{n['mismatch'] + n['pass_only']} passing steps without one")
    differing = sorted(d.patches.differing)
    print("final patches differ in: " + (", ".join(differing) if differing else "no file"))
    shown = d.ranked if args.all else d.top(args.top)
    if not shown:
        print("\nno candidate steps")
        return
    print(f"\nTop {len(shown)} steps in the FAILING run "
          f"(full step: python3 -m forkpoint show {pair.failing.key} --step N)")
    for i, r in enumerate(shown, 1):
        also = f"  (also: {', '.join(r.kinds[1:])})" if len(r.kinds) > 1 else ""
        print(f"{i:2d}. step {r.step:<4d} score {r.score:<5.2f} {r.kind}{' +patch' if r.bonus else ''}{also}")
        print(f"    {r.reason}")
    if getattr(args, "html", None):
        print(f"\nHTML view: {write_pair_html(pair, d, args.html)}")


def write_pair_html(pair: Pair, d, out: str):
    """Write the self-contained HTML view of a diagnosed pair. The blind guard must have run already."""
    from .html import write_html
    from .signature import load_trace

    def patch(tr) -> str:
        return tr.patch_path.read_text(errors="replace") if tr.patch_path else ""
    return write_html(pair, d, load_trace(pair.passing.trace_path), load_trace(pair.failing.trace_path),
                      patch(pair.passing), patch(pair.failing), out)
