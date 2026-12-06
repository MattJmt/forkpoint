"""The seeded draw of the held-out set (docs/protocol.md, "Held-out set").

From the held-out suite, take the tasks that have both passing and failing runs. Among those with
at least two failing runs, pick `n_tasks` at random. For each task, draw an accuracy pair (a random
failing run with a random passing run) and a pilot pair (a different failing run with a random
passing run). The seed is recorded with every row, so the draw can be redone.
"""
from __future__ import annotations

import csv
import datetime as dt
import random
from dataclasses import dataclass
from pathlib import Path

from .runs import DATA, HELDOUT_SUITE, RUNS, Pair, all_pairs

DRAW_FILE = DATA / "heldout_draw.csv"
DRAW_FIELDS = ["task", "instance", "role", "pair", "fail_run", "pass_run", "seed", "drawn_at"]


@dataclass(frozen=True)
class Drawn:
    role: str            # "accuracy" or "pilot"
    pair: Pair


def flipping_tasks(suite: str = HELDOUT_SUITE, root: Path = RUNS) -> dict[int, tuple[list, list]]:
    """task -> (passing runs, failing runs), for tasks that have both. Runs are sorted by name."""
    by_task: dict[int, tuple[dict, dict]] = {}
    for p in all_pairs(suite, root):
        passes, fails = by_task.setdefault(p.task, ({}, {}))
        passes[p.passing.run] = p.passing
        fails[p.failing.run] = p.failing
    return {t: ([passes[k] for k in sorted(passes)], [fails[k] for k in sorted(fails)])
            for t, (passes, fails) in sorted(by_task.items())}


def draw(seed: int, n_tasks: int = 12, suite: str = HELDOUT_SUITE, root: Path = RUNS) -> list[Drawn]:
    rng = random.Random(seed)
    tasks = flipping_tasks(suite, root)
    eligible = sorted(t for t, (_, fails) in tasks.items() if len(fails) >= 2)
    chosen = sorted(rng.sample(eligible, min(n_tasks, len(eligible))))
    out: list[Drawn] = []
    for t in chosen:
        passes, fails = tasks[t]
        acc_fail = rng.choice(fails)
        acc_pass = rng.choice(passes)
        pilot_fail = rng.choice([f for f in fails if f.run != acc_fail.run])
        pilot_pass = rng.choice(passes)
        out.append(Drawn("accuracy", Pair(passing=acc_pass, failing=acc_fail)))
        out.append(Drawn("pilot", Pair(passing=pilot_pass, failing=pilot_fail)))
    return out


def write_draw(rows: list[Drawn], seed: int, path: Path = DRAW_FILE, force: bool = False) -> Path:
    if path.exists() and not force:
        raise SystemExit(f"{path} exists; the draw is fixed once made. Pass --force to redo it.")
    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=DRAW_FIELDS)
        w.writeheader()
        for d in rows:
            p = d.pair
            w.writerow({"task": p.task, "instance": p.failing.instance, "role": d.role, "pair": p.id,
                        "fail_run": p.failing.run, "pass_run": p.passing.run, "seed": seed, "drawn_at": now})
    return path


def read_draw(path: Path = DRAW_FILE) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def run(args) -> None:
    tasks = flipping_tasks()
    eligible = [t for t, (_, fails) in tasks.items() if len(fails) >= 2]
    rows = draw(args.seed, args.tasks)
    path = write_draw(rows, args.seed, force=args.force)
    print(f"Held-out suite {HELDOUT_SUITE}: {len(tasks)} tasks flip between pass and fail, "
          f"{len(eligible)} have at least two failing runs.")
    if len(eligible) < args.tasks:
        print(f"Only {len(eligible)} tasks qualify, so all of them are drawn (asked for {args.tasks}).")
    print(f"Seed {args.seed}. {len(rows)} pairs written to {path}:\n")
    print(f"{'task':>4}  {'role':<9} pair")
    for d in rows:
        print(f"{d.pair.task:>4}  {d.role:<9} {d.pair.id}")
