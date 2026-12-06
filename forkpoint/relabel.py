"""`relabel`: record a new label for a failing run that already has one.

The new row is appended to the labels file; nothing is removed. Every reader takes the last row
per failing run, so the new label is the one used and the old one stays on record. A relabel is
written after the first label has been seen alongside tool output, so it is not blind. The
protocol's change log says when this was allowed and what had been seen; the note on the row says
why the first label was wrong. The timed session that produced the first label is not touched.
"""
from __future__ import annotations

import datetime as dt

from .runs import find_pair
from .session import CAUSES, WORK, _ask, labels, prepare_workdir, save_label
from .trace import read_trace


def run(args) -> None:
    pair = find_pair(args.pair)
    old = labels(pair.suite).get(pair.failing.key)
    if old is None:
        raise SystemExit(f"{pair.failing.key} has no label yet; use `session`.")
    n_fail = len(read_trace(pair.failing.trace_path).steps)
    d = WORK / pair.id
    if not d.exists():
        d = prepare_workdir(pair)
    print(f"Current label for {pair.failing.key}: step {old['step']} "
          f"(window {old['window_lo']}-{old['window_hi']}), {old['cause']}.")
    print(f"Materials: {d}")
    print("This relabel is untimed and is recorded as post-hoc (not blind). Nothing is deleted:")
    print("the old row stays in the file, and the new row is used from now on.")
    step = _ask(f"New label step (1-{n_fail}): ", range(1, n_fail + 1), int)
    for i, c in enumerate(CAUSES, 1):
        print(f"  {i}. {c}")
    cause = CAUSES[_ask("Cause number: ", range(1, len(CAUSES) + 1), int) - 1]
    why = input("Why the first label was wrong (required): ").strip()
    while not why:
        why = input("Required, one line: ").strip()
    note = (f"relabel {dt.date.today().isoformat()} (post-hoc, see protocol change log); "
            f"replaces step {old['step']} {old['cause']}: {why}")
    save_label(pair, step, cause, note, n_fail)
