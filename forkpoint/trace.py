"""Read one harness trace (run.jsonl) into numbered steps.

A step is one tool call together with its result. Steps are numbered from 1 in file order.
Labels, timed sessions and Forkpoint's candidates all refer to these numbers.

The traces come from the Assignment 3 harness (madsOpt_logs/<task>/run.jsonl) and the
Assignment 4 harness (madsServe_logs/<task>/run.jsonl), which share one event format:
run_start, api_request (model tier and token counts), api_retry, tool_call, tool_result and
run_end. The model's own text is not logged, so a trace holds actions and their results only.
"""
from __future__ import annotations

import gzip
import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Step:
    n: int            # 1-based step number within the trace
    attempt: int      # 0-based; a new attempt starts after a finished session ("Session finished")
    iteration: int    # the harness's loop iteration, as logged
    tier: str         # model_id of the most recent api_request
    tool: str
    args: dict
    result: str
    is_error: bool
    ts: str


@dataclass
class Trace:
    steps: list[Step] = field(default_factory=list)
    stop_reasons: list[str] = field(default_factory=list)   # run_end reasons, in order
    retries: int = 0                                         # api_retry events
    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0


def _open(path: Path):
    path = Path(path)
    return gzip.open(path, "rt", encoding="utf-8") if path.suffix == ".gz" else open(path, encoding="utf-8")


def read_trace(path: str | Path) -> Trace:
    trace = Trace()
    tier = "?"
    attempt = 0
    ended = False         # the previous attempt has finished; the next tool call opens a new one
    pending: Step | None = None
    with _open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = ev.get("event")
            if kind == "api_request":
                tier = ev.get("model_id", tier)
                trace.requests += 1
                trace.prompt_tokens += ev.get("prompt_tokens", 0) or 0
                trace.completion_tokens += ev.get("completion_tokens", 0) or 0
            elif kind == "api_retry":
                trace.retries += 1
            elif kind == "tool_call":
                if ended:
                    attempt += 1
                    ended = False
                pending = Step(n=len(trace.steps) + 1, attempt=attempt, iteration=ev.get("iteration", -1),
                               tier=tier, tool=ev.get("tool_name", "?"), args=ev.get("arguments") or {},
                               result="", is_error=False, ts=ev.get("timestamp", ""))
                trace.steps.append(pending)
            elif kind == "tool_result":
                if pending is not None and pending.tool == ev.get("tool_name"):
                    pending.result = ev.get("result", "") or ""
                    pending.is_error = bool(ev.get("is_error"))
                    if pending.tool == "done" and pending.result.startswith("Session finished"):
                        ended = True
                pending = None
            elif kind == "run_end":
                trace.stop_reasons.append(ev.get("reason", "?"))
                ended = True
    return trace


def _one_line(text: str, width: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= width else text[: width - 1] + "…"


def target(step: Step) -> str:
    """The step's main argument: the command, path or pattern it acts on."""
    a = step.args
    if step.tool == "bash":
        return a.get("command", "")
    if step.tool == "read_file":
        rng = ""
        if "start_line" in a:
            rng = f":{a.get('start_line')}-{a.get('end_line', '')}"
        return f"{a.get('path', '')}{rng}"
    if step.tool in ("edit_file", "write_file"):
        return a.get("path", "")
    if step.tool == "search":
        where = a.get("path") or a.get("glob") or ""
        return f"{a.get('pattern', '')!r} {where}".strip()
    if step.tool == "done":
        return a.get("summary", "")
    return json.dumps(a)[:200]


def first_result_line(step: Step) -> str:
    for line in step.result.splitlines():
        if line.strip():
            return line.strip()
    return ""


def render(trace: Trace, width: int = 160) -> str:
    """A plain numbered listing of one trace: one line per step, with attempt and tier changes marked.

    This is the shared view every condition uses (manual, model baseline and Forkpoint), so that
    answers refer to the same step numbers. It shows only what the raw file holds.
    """
    out = []
    last_attempt, last_tier = None, None
    for s in trace.steps:
        if s.attempt != last_attempt:
            out.append(f"---- attempt {s.attempt} ----")
            last_attempt = s.attempt
        if s.tier != last_tier:
            out.append(f"---- model: {s.tier} ----")
            last_tier = s.tier
        err = " [error]" if s.is_error else ""
        line = f"{s.n:4d}  {s.tool:<10} {_one_line(target(s), 70):<70}  -> {_one_line(first_result_line(s), 200)}{err}"
        out.append(line if len(line) <= width else line[: width - 1] + "…")
    if trace.stop_reasons:
        out.append(f"---- stop reasons: {', '.join(trace.stop_reasons)} ----")
    return "\n".join(out)


def render_step(step: Step) -> str:
    """One step in full: every argument and the whole result."""
    lines = [f"step {step.n}  attempt {step.attempt}  iteration {step.iteration}  model {step.tier}  {step.ts}",
             f"tool: {step.tool}"]
    for k, v in step.args.items():
        lines.append(f"--- {k} ---\n{v}")
    lines.append(f"--- result{' (error)' if step.is_error else ''} ---\n{step.result}")
    return "\n".join(lines)
