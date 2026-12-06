#!/usr/bin/env python3
"""The model baseline: Claude on every pair, in the conditions of docs/protocol.md ("Opus conditions").

Conditions and models (protocol, addition B):

    B1  failing trace only, every step in full          claude-opus-5-5
    B2  both traces, every step in full                 claude-opus-5-5, claude-fable-5-2, claude-haiku-5-5
    B3  Forkpoint's divergent stretches, aligned        claude-opus-5-5, claude-fable-5-2, claude-haiku-5-5

Every condition gets the same task statement (data/tasks.json, written by scripts/import_tasks.py),
the same gradings, the same final patches, the same step numbering (forkpoint.trace.render) and
the same answer format: three candidate steps of the failing run, each with one protocol cause.
Three samples per model and condition, effort `high`, every other setting at its default. A
refusal or an error is recorded as a failed sample; no fallback to another model is ever made.

Transports:

    --mode direct     the Anthropic SDK, one streamed call at a time               transport "sdk"
    --mode batch      the SDK's Message Batches API (half price, up to 24 h)       transport "sdk"
    --mode headless   the local Claude Code CLI (`claude -p`), signed in with a     transport "headless"
                      subscription; for when there is no API key. Our system prompt
                      replaces Claude Code's own (--system-prompt); tools are off.

Setup (Forkpoint itself is standard-library; only the SDK transports need the package):

    python3 -m venv .venv && .venv/bin/pip install anthropic
    export ANTHROPIC_API_KEY=...            # or a profile from `ant auth login`

Usage:

    .venv/bin/python scripts/baseline.py PAIR [PAIR ...] [--dry-run]
        [--models opus,fable,haiku] [--conditions B1,B2,B3] [--samples 3] [--context 3]
        [--mode direct|batch|headless] [--concurrency N] [--redo]
    .venv/bin/python scripts/baseline.py --collect BATCH_ID [--wait]

`--dry-run` writes the exact prompts to results/baseline/<pair>/prompts/ and prints their sizes;
it makes no model call (it counts tokens with the API only if a key is set, else chars/4).
Each call writes results/baseline/<pair>/<model>_<cond>_<sample>[.headless].json and a row in
results/baseline/calls.csv; the `transport` field and the file suffix keep SDK and CLI results apart.

Blinding (protocol): development pairs refuse until all 7 manual sessions exist; held-out pairs
refuse until the `frozen` tag exists; FORKPOINT_UNBLIND=1 overrides. When a `frozen` tag exists,
prompts/ must be identical to the tagged version, or the script stops.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import string
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from forkpoint.condense import condense, render_full          # noqa: E402
from forkpoint.config import Config                            # noqa: E402
from forkpoint.diffcmd import blind_guard                      # noqa: E402
from forkpoint.rank import diagnose_pair                       # noqa: E402
from forkpoint.runs import DATA, Pair, find_pair               # noqa: E402
from forkpoint.session import CAUSES, _grading_lines, repo_rev  # noqa: E402
from forkpoint.signature import load_trace                     # noqa: E402

PROMPTS = REPO / "prompts"
# FORKPOINT_BASELINE_DIR redirects the output, e.g. to a holding folder while the labeller is still blind
def _rel(p: Path) -> str:
    """Repo-relative path when inside the repo, else absolute (the results folder may be redirected)."""
    try:
        return str(p.relative_to(REPO))
    except ValueError:
        return str(p)


RESULTS = Path(__import__("os").environ.get("FORKPOINT_BASELINE_DIR") or REPO / "results" / "baseline")
TASKS = DATA / "tasks.json"

MODELS = {"opus": "claude-opus-5-5", "fable": "claude-fable-5-2", "haiku": "claude-haiku-5-5"}
MATRIX = {"opus": ("B1", "B2", "B3"), "fable": ("B2", "B3"), "haiku": ("B2", "B3")}
EFFORT = "high"
MAX_TOKENS = 32_000
TIMEOUT_S = 1800

# List prices, USD per million tokens (input, output). Haiku 5.5 costs more past 100k input tokens.
PRICES = {"claude-opus-5-5": (4.00, 20.00), "claude-fable-5-2": (8.00, 40.00), "claude-haiku-5-5": (0.10, 0.50)}
HAIKU_LONG = (0.50, 2.50)
BATCH_FACTOR = 0.5

SCHEMA = {
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "step": {"type": "integer"},
                    "cause": {"type": "string", "enum": CAUSES},
                    "reason": {"type": "string"},
                },
                "required": ["step", "cause", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["candidates"],
    "additionalProperties": False,
}

CSV_FIELDS = ["timestamp", "pair", "suite", "task", "pass_run", "fail_run", "model", "model_id", "model_used",
              "condition", "sample", "mode", "transport", "input_tokens", "cache_creation_tokens",
              "cache_read_tokens", "output_tokens", "cost_usd", "cost_cli_usd", "wall_s", "stop_reason",
              "parsed_ok", "steps", "causes", "error", "repo_rev", "prompt_sha", "cli_version", "file"]

_CSV_LOCK = threading.Lock()
_PRINT_LOCK = threading.Lock()


# --------------------------------------------------------------------------- prompts

def cost_usd(model_id: str, input_tokens: int, output_tokens: int, mode: str) -> float:
    """Cost at the list price. Cached input tokens are charged as plain input here (an upper bound)."""
    pin, pout = PRICES[model_id]
    if model_id == "claude-haiku-5-5" and input_tokens > 100_000:
        pin, pout = HAIKU_LONG
    c = (input_tokens * pin + output_tokens * pout) / 1e6
    return round(c * (BATCH_FACTOR if mode == "batch" else 1.0), 6)


def check_prompts_frozen() -> None:
    tags = subprocess.run(["git", "-C", str(REPO), "tag", "-l", "frozen"], capture_output=True, text=True).stdout
    if tags.strip() != "frozen":
        return
    diff = subprocess.run(["git", "-C", str(REPO), "diff", "--stat", "frozen", "--", "prompts/"],
                          capture_output=True, text=True).stdout.strip()
    untracked = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain", "--", "prompts/"],
                               capture_output=True, text=True).stdout.strip()
    if diff or untracked:
        raise SystemExit("prompts/ differ from the `frozen` tag; the protocol fixes the prompts before the freeze.\n"
                         + (diff + "\n" if diff else "") + untracked)


def load_tasks() -> dict:
    if not TASKS.exists():
        raise SystemExit(f"{TASKS} is missing; run scripts/import_tasks.py first")
    return json.loads(TASKS.read_text())


def _template(name: str) -> string.Template:
    return string.Template((PROMPTS / name).read_text(encoding="utf-8"))


def _patch_text(tr) -> str:
    if not tr.patch_path:
        return "(the run wrote no patch)"
    text = tr.patch_path.read_text(errors="replace").rstrip()
    return text or "(the run wrote an empty patch)"


def build_prompts(pair: Pair, condition: str, context: int = 3, cfg: Config | None = None) -> tuple[str, str, dict]:
    """(system, user, info) for one pair and condition. Deterministic."""
    tasks = load_tasks()
    task = tasks.get(pair.passing.instance)
    if task is None:
        raise SystemExit(f"no task statement for {pair.passing.instance}; run scripts/import_tasks.py")
    passing, failing = load_trace(pair.passing.trace_path), load_trace(pair.failing.trace_path)
    values = {
        "pair_id": pair.id, "task": pair.task, "instance": pair.passing.instance, "repo": task.get("repo", ""),
        "problem_statement": task.get("problem_statement", "").strip(),
        "requirements": task.get("requirements", "").strip() or "(none given)",
        "interface": task.get("interface", "").strip() or "(none given)",
        "pass_run": pair.passing.run, "fail_run": pair.failing.run,
        "pass_gradings": "\n".join(_grading_lines(pair.passing)),
        "fail_gradings": "\n".join(_grading_lines(pair.failing)),
        "pass_patch": _patch_text(pair.passing), "fail_patch": _patch_text(pair.failing),
        "n_pass": len(passing.steps), "n_fail": len(failing.steps), "context": context,
    }
    info = {"n_pass": len(passing.steps), "n_fail": len(failing.steps), "context": context}
    if condition == "B1":
        values["fail_steps_full"] = render_full(failing)
    elif condition == "B2":
        values["pass_steps_full"] = render_full(passing)
        values["fail_steps_full"] = render_full(failing)
    elif condition == "B3":
        d = diagnose_pair(pair, cfg or Config())
        c = condense(d, passing, failing, context=context)
        values["condensed"] = c.text
        info.update(stretches=len(c.stretches), shown_fail=c.shown_fail, shown_pass=c.shown_pass)
    else:
        raise SystemExit(f"unknown condition {condition}")
    tpl = _template(f"user_{condition}.txt")
    # Check the template's own placeholders, not the finished text: traces and patches may contain
    # literal shell variables such as ${VAR}, which are content, not placeholders.
    missing = sorted(set(tpl.get_identifiers()) - set(values))
    if missing:
        raise SystemExit(f"unfilled placeholder(s) in prompts/user_{condition}.txt: {', '.join(missing)}")
    user = tpl.substitute(values)
    system = (PROMPTS / "system.txt").read_text(encoding="utf-8").strip()
    info["prompt_sha"] = hashlib.sha256((system + "\n\n" + user).encode("utf-8")).hexdigest()[:16]
    return system, user, info


# --------------------------------------------------------------------------- answers and records

def parse_answer(text: str, n_fail: int) -> tuple[dict | None, str]:
    """The answer JSON -> (parsed, problem). `problem` is empty when the answer is well-formed."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        return None, f"not JSON: {e}"
    cands = data.get("candidates") if isinstance(data, dict) else None
    if not isinstance(cands, list) or not cands:
        return None, "no candidates list"
    problems = []
    if len(cands) != 3:
        problems.append(f"{len(cands)} candidates instead of 3")
    for c in cands:
        if not isinstance(c, dict) or not isinstance(c.get("step"), int):
            problems.append("candidate without an integer step")
        elif not 1 <= c["step"] <= n_fail:
            problems.append(f"step {c['step']} outside 1-{n_fail}")
        if isinstance(c, dict) and c.get("cause") not in CAUSES:
            problems.append(f"unknown cause {c.get('cause')!r}")
    return data, "; ".join(problems)


@dataclass
class CallResult:
    """What one model call produced, whichever transport made it."""
    transport: str                          # "sdk" or "headless"
    stop_reason: str | None = None
    answer_text: str | None = None          # the model's answer, as JSON text
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_creation_tokens: int | None = None
    cache_read_tokens: int | None = None
    model_used: str | None = None           # the model the transport reports
    cost_cli_usd: float | None = None       # headless only: the CLI's own total_cost_usd
    wall_s: float | None = None
    raw: object = None                      # the full response, JSON-serialisable
    error: str = ""                         # non-empty: a failed sample
    stderr: str = ""
    extra: dict = field(default_factory=dict)


def out_path(pair: Pair, model: str, cond: str, sample: int, transport: str = "sdk") -> Path:
    suffix = ".headless.json" if transport == "headless" else ".json"
    return RESULTS / pair.id / f"{model}_{cond}_{sample}{suffix}"


def record(pair: Pair, model: str, cond: str, sample: int, mode: str, info: dict, r: CallResult) -> Path:
    """Write the per-call JSON and the CSV row."""
    model_id = MODELS[model]
    rec = {"pair": pair.id, "suite": pair.suite, "task": pair.task, "pass_run": pair.passing.run,
           "fail_run": pair.failing.run, "model": model, "model_id": model_id, "model_used": r.model_used,
           "condition": cond, "sample": sample, "mode": mode, "transport": r.transport, "effort": EFFORT,
           "max_tokens": MAX_TOKENS if r.transport == "sdk" else None,
           "timestamp": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "repo_rev": repo_rev(),
           "prompt_sha": info["prompt_sha"], "n_fail": info["n_fail"], "n_pass": info["n_pass"],
           "wall_s": r.wall_s, "error": r.error, "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
           "cache_creation_tokens": r.cache_creation_tokens, "cache_read_tokens": r.cache_read_tokens,
           "cost_usd": None, "cost_cli_usd": r.cost_cli_usd, "stop_reason": r.stop_reason, "parsed_ok": False,
           "parse_problem": "", "answer": None, "raw": r.raw, "stderr": r.stderr, **r.extra}
    if r.input_tokens is not None and r.output_tokens is not None:
        billed_in = r.input_tokens + (r.cache_creation_tokens or 0) + (r.cache_read_tokens or 0)
        rec["cost_usd"] = cost_usd(model_id, billed_in, r.output_tokens, mode)
    if not r.error:
        if r.stop_reason == "refusal":
            rec["parse_problem"] = "refusal: recorded as a failed sample (no fallback model)"
        elif r.answer_text is None:
            rec["parse_problem"] = "no answer text"
        else:
            answer, problem = parse_answer(r.answer_text, info["n_fail"])
            rec.update(answer=answer, parsed_ok=answer is not None and not problem, parse_problem=problem)
    path = out_path(pair, model, cond, sample, r.transport)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    cands = (rec["answer"] or {}).get("candidates") or []
    row = {k: rec.get(k, "") for k in CSV_FIELDS}
    row.update(steps=";".join(str(c.get("step")) for c in cands if isinstance(c, dict)),
               causes=";".join(str(c.get("cause")) for c in cands if isinstance(c, dict)),
               file=_rel(path), error=r.error or rec["parse_problem"],
               cli_version=r.extra.get("cli_version", ""))
    with _CSV_LOCK:
        new = not (RESULTS / "calls.csv").exists()
        with open(RESULTS / "calls.csv", "a", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
            if new:
                w.writeheader()
            w.writerow(row)
    return path


def _report(pair: Pair, model: str, cond: str, sample: int, path: Path) -> None:
    rec = json.loads(path.read_text())
    cost = f"${rec['cost_usd']:.3f}" if rec["cost_usd"] is not None else "cost n/a"
    status = ("ERROR " + rec["error"][:120]) if rec["error"] else \
        f"{rec['stop_reason']}, {rec['input_tokens']} in / {rec['output_tokens']} out, {cost}, " \
        f"parsed={'yes' if rec['parsed_ok'] else 'NO: ' + rec['parse_problem']}"
    with _PRINT_LOCK:
        print(f"  {pair.id} {model} {cond} #{sample} [{rec['transport']}]: {status}, {rec['wall_s']}s")


# --------------------------------------------------------------------------- the SDK transport

def request_params(model: str, system: str, user: str) -> dict:
    return {"model": MODELS[model], "max_tokens": MAX_TOKENS, "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}}}


def client():
    import anthropic
    return anthropic.Anthropic(timeout=TIMEOUT_S, max_retries=2)


def from_message(message, wall_s: float | None = None) -> CallResult:
    u = message.usage
    text = "".join(getattr(b, "text", "") for b in message.content if getattr(b, "type", "") == "text")
    return CallResult("sdk", stop_reason=message.stop_reason, answer_text=text, input_tokens=u.input_tokens,
                      output_tokens=u.output_tokens,
                      cache_creation_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
                      cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0, model_used=message.model,
                      wall_s=wall_s, raw=message.model_dump(mode="json"), extra={"message_id": message.id})


def call_direct(cl, pair: Pair, model: str, cond: str, sample: int, system: str, user: str, info: dict) -> None:
    import anthropic
    t0 = time.monotonic()
    try:
        with cl.messages.stream(**request_params(model, system, user)) as stream:
            msg = stream.get_final_message()
    except (anthropic.APIStatusError, anthropic.APIConnectionError) as e:
        r = CallResult("sdk", wall_s=round(time.monotonic() - t0, 1), error=f"{type(e).__name__}: {str(e)[:300]}")
    else:
        r = from_message(msg, round(time.monotonic() - t0, 1))
    _report(pair, model, cond, sample, record(pair, model, cond, sample, "direct", info, r))


def submit_batch(cl, jobs: list[tuple[Pair, str, str, int, str, str, dict]]) -> None:
    requests, meta = [], {}
    for pair, model, cond, sample, system, user, info in jobs:
        key = f"{pair.id}|{model}|{cond}|{sample}"
        cid = key if len(key) <= 64 else hashlib.sha256(key.encode()).hexdigest()[:40]
        requests.append({"custom_id": cid, "params": request_params(model, system, user)})
        meta[cid] = {"pair": pair.id, "model": model, "cond": cond, "sample": sample, "info": info}
    batch = cl.messages.batches.create(requests=requests)
    (RESULTS / "batches").mkdir(parents=True, exist_ok=True)
    (RESULTS / "batches" / f"{batch.id}.json").write_text(json.dumps(
        {"batch_id": batch.id, "created_at": str(batch.created_at), "repo_rev": repo_rev(), "requests": meta},
        indent=1) + "\n")
    print(f"batch {batch.id} submitted with {len(requests)} requests; status {batch.processing_status}.\n"
          f"Collect with: scripts/baseline.py --collect {batch.id} [--wait]")


def collect_batch(cl, batch_id: str, wait: bool) -> None:
    meta_path = RESULTS / "batches" / f"{batch_id}.json"
    if not meta_path.exists():
        raise SystemExit(f"no record of batch {batch_id} under {meta_path.parent}")
    meta = json.loads(meta_path.read_text())["requests"]
    while True:
        b = cl.messages.batches.retrieve(batch_id)
        if b.processing_status == "ended":
            break
        print(f"batch {batch_id}: {b.processing_status}, counts {b.request_counts}")
        if not wait:
            return
        time.sleep(60)
    done = 0
    for res in cl.messages.batches.results(batch_id):
        m = meta.get(res.custom_id)
        if m is None:
            print(f"  unknown custom_id {res.custom_id}, skipped")
            continue
        pair = find_pair(m["pair"])
        system, user, info = build_prompts(pair, m["cond"], context=m["info"].get("context", 3))
        if info["prompt_sha"] != m["info"]["prompt_sha"]:
            print(f"  warning: prompts for {res.custom_id} changed since submission; recorded with the current sha")
        if res.result.type == "succeeded":
            r = from_message(res.result.message)
        else:
            err = getattr(getattr(res.result, "error", None), "message", None) or res.result.type
            r = CallResult("sdk", error=str(err)[:300])
        _report(pair, m["model"], m["cond"], m["sample"], record(pair, m["model"], m["cond"], m["sample"], "batch", info, r))
        done += 1
    print(f"{done} results recorded under {RESULTS}")


# --------------------------------------------------------------------------- the headless transport

CLI = "claude"
RETRY_WAITS = (60, 120, 300)
_LIMIT_RE = re.compile(r"rate[ _-]?limit|too many requests|overloaded|usage limit|limit reached|capacity|"
                       r"\b(429|529)\b|try again later|out of extra usage", re.I)


def cli_version() -> str:
    try:
        return subprocess.run([CLI, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError) as e:
        return f"unknown ({type(e).__name__})"


def headless_command(model_id: str, system: str) -> list[str]:
    """`claude -p` with our system prompt in place of Claude Code's own, no tools, no saved session."""
    return [CLI, "-p", "--model", model_id, "--tools", "", "--no-session-persistence", "--output-format", "json",
            "--json-schema", json.dumps(SCHEMA), "--system-prompt", system, "--effort", EFFORT]


def parse_cli_output(stdout: str, stderr: str, returncode: int) -> CallResult:
    """Turn one `claude -p --output-format json` run into a CallResult. Pure; unit-tested on fixtures."""
    r = CallResult("headless", stderr=stderr.strip())
    data = None
    text = stdout.strip()
    if text:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            # the JSON object may be preceded or followed by stray lines
            start, end = text.find("{"), text.rfind("}")
            if 0 <= start < end:
                try:
                    data = json.loads(text[start:end + 1])
                except json.JSONDecodeError:
                    data = None
    if not isinstance(data, dict):
        tail = (stderr.strip() or text)[-300:]
        r.error = f"exit {returncode}, no JSON on stdout" + (f": {tail}" if tail else "")
        r.extra["rate_limited"] = bool(_LIMIT_RE.search(stdout + "\n" + stderr))
        return r
    r.raw = data
    usage = data.get("usage") or {}
    r.input_tokens = usage.get("input_tokens")
    r.output_tokens = usage.get("output_tokens")
    r.cache_creation_tokens = usage.get("cache_creation_input_tokens")
    r.cache_read_tokens = usage.get("cache_read_input_tokens")
    r.cost_cli_usd = data.get("total_cost_usd")
    r.stop_reason = data.get("stop_reason")
    mu = data.get("modelUsage") or {}
    if isinstance(mu, dict) and mu:
        # The CLI makes side calls of its own (a few output tokens, the prompt as input) with its default
        # small model. The model that answered is the one that produced the output tokens.
        def out_tokens(k):
            return (mu[k] or {}).get("outputTokens", 0) if isinstance(mu[k], dict) else 0
        r.model_used = max(mu, key=out_tokens)
        r.extra["models_in_usage"] = sorted(mu)
        r.extra["side_calls"] = {k: mu[k] for k in mu if k != r.model_used}
        r.extra["model_usage"] = mu.get(r.model_used)
    r.extra["duration_api_ms"] = data.get("duration_api_ms")
    r.extra["num_turns"] = data.get("num_turns")
    message = str(data.get("result") or "")
    if returncode != 0 or data.get("is_error") or data.get("subtype") not in (None, "success"):
        r.error = f"exit {returncode}, {data.get('subtype') or 'error'}: {message[:300]}"
    elif "structured_output" not in data or data.get("structured_output") is None:
        r.error = "no structured_output in the CLI result" + (f": {message[:200]}" if message else "")
    else:
        r.answer_text = json.dumps(data["structured_output"])
    r.extra["rate_limited"] = bool(_LIMIT_RE.search(message + "\n" + stderr)) if r.error else False
    return r


def call_headless(pair: Pair, model: str, cond: str, sample: int, system: str, user: str, info: dict,
                  version: str) -> None:
    """One call through the CLI, with up to three retries on anything that looks like a limit."""
    model_id = MODELS[model]
    cwd = tempfile.mkdtemp(prefix="forkpoint-headless-")   # empty: no CLAUDE.md for the CLI to pick up
    attempts: list[str] = []
    t_all = time.monotonic()
    for i in range(len(RETRY_WAITS) + 1):
        t0 = time.monotonic()
        try:
            proc = subprocess.run(headless_command(model_id, system), input=user, capture_output=True, text=True,
                                  cwd=cwd, timeout=TIMEOUT_S)
            r = parse_cli_output(proc.stdout, proc.stderr, proc.returncode)
        except subprocess.TimeoutExpired:
            r = CallResult("headless", error=f"CLI timed out after {TIMEOUT_S}s")
        except OSError as e:
            r = CallResult("headless", error=f"cannot run {CLI}: {e}")
        r.wall_s = round(time.monotonic() - t0, 1)
        if not r.error or not r.extra.get("rate_limited") or i == len(RETRY_WAITS):
            break
        attempts.append(f"attempt {i + 1}: {r.error[:160]}")
        with _PRINT_LOCK:
            print(f"  {pair.id} {model} {cond} #{sample}: limit message, retrying in {RETRY_WAITS[i]}s")
        time.sleep(RETRY_WAITS[i])
    r.extra.update(cli_version=version, system_prompt="replaced: --system-prompt (Claude Code's default not sent)",
                   effort=f"{EFFORT} (--effort)", retries=attempts, wall_total_s=round(time.monotonic() - t_all, 1),
                   command=[a if a != system else "<prompts/system.txt>" for a in headless_command(model_id, system)],
                   model_ok=(r.model_used or "").startswith(model_id))
    if r.model_used and not r.extra["model_ok"] and not r.error:
        r.error = f"answered by {r.model_used}, not {model_id}: recorded as a failed sample"
    _report(pair, model, cond, sample, record(pair, model, cond, sample, "headless", info, r))


def rebuild_csv() -> int:
    """Regenerate results/baseline/calls.csv from the per-call JSON files (the files are the record)."""
    rows = []
    for path in sorted(RESULTS.glob("*/*.json")):
        rec = json.loads(path.read_text())
        if "transport" not in rec:
            continue
        cands = (rec.get("answer") or {}).get("candidates") or []
        row = {k: rec.get(k, "") for k in CSV_FIELDS}
        row.update(steps=";".join(str(c.get("step")) for c in cands if isinstance(c, dict)),
                   causes=";".join(str(c.get("cause")) for c in cands if isinstance(c, dict)),
                   file=_rel(path), error=rec.get("error") or rec.get("parse_problem", ""),
                   cli_version=rec.get("cli_version", ""))
        rows.append(row)
    rows.sort(key=lambda r: (r["timestamp"], r["file"]))
    with open(RESULTS / "calls.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        w.writeheader()
        w.writerows(rows)
    return len(rows)


# --------------------------------------------------------------------------- main

def dry_run(pair: Pair, jobs_for_pair: list[tuple[str, str]], context: int, count_with_api: bool) -> None:
    pdir = RESULTS / pair.id / "prompts"
    pdir.mkdir(parents=True, exist_ok=True)
    cl = client() if count_with_api else None
    seen = set()
    for model, cond in jobs_for_pair:
        system, user, info = build_prompts(pair, cond, context)
        if cond not in seen:
            (pdir / f"{cond}.system.txt").write_text(system + "\n", encoding="utf-8")
            (pdir / f"{cond}.user.txt").write_text(user, encoding="utf-8")
            seen.add(cond)
        chars = len(system) + len(user)
        if cl is not None:
            n = cl.messages.count_tokens(model=MODELS[model], system=system,
                                         messages=[{"role": "user", "content": user}]).input_tokens
            est = f"{n} input tokens (API count)"
        else:
            est = f"about {chars // 4} input tokens (chars/4; no API key, so not counted)"
        extra = f", {info['stretches']} stretches, {info['shown_fail']}/{info['n_fail']} failing steps shown" \
            if cond == "B3" else ""
        print(f"  {model:<5} {cond}: {chars:>8} chars, {est}{extra}")
    print(f"  prompts written to {_rel(pdir)}/")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pairs", nargs="*", help="pair ids, as `python3 -m forkpoint pairs` prints them")
    ap.add_argument("--models", default="opus,fable,haiku")
    ap.add_argument("--conditions", default="B1,B2,B3")
    ap.add_argument("--samples", type=int, default=3)
    ap.add_argument("--context", type=int, default=3, help="aligned steps of context around each divergence (B3)")
    ap.add_argument("--mode", choices=["direct", "batch", "headless"], default="direct")
    ap.add_argument("--concurrency", type=int, default=1, help="parallel calls (headless mode only)")
    ap.add_argument("--dry-run", action="store_true", help="write the prompts and estimate tokens; no model call")
    ap.add_argument("--redo", action="store_true", help="rerun calls whose result file exists")
    ap.add_argument("--collect", metavar="BATCH_ID", help="fetch the results of a submitted batch")
    ap.add_argument("--wait", action="store_true", help="with --collect: poll until the batch has ended")
    ap.add_argument("--rebuild-csv", action="store_true", help="regenerate calls.csv from the per-call JSON files")
    args = ap.parse_args()

    if args.rebuild_csv:
        print(f"{rebuild_csv()} rows written to {RESULTS / 'calls.csv'}")
        return
    check_prompts_frozen()
    if args.collect:
        collect_batch(client(), args.collect, args.wait)
        return
    if not args.pairs:
        ap.error("give at least one pair id (or --collect)")
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    conds = [c.strip() for c in args.conditions.split(",") if c.strip()]
    for m in models:
        if m not in MODELS:
            ap.error(f"unknown model {m}; choose from {', '.join(MODELS)}")
    for c in conds:
        if c not in ("B1", "B2", "B3"):
            ap.error(f"unknown condition {c}")

    pairs = [find_pair(p) for p in args.pairs]
    for pair in pairs:
        blind_guard(pair)
    plan = [(m, c) for m in models for c in conds if c in MATRIX[m]]

    if args.dry_run:
        for pair in pairs:
            print(f"{pair.id}:")
            dry_run(pair, plan, args.context, count_with_api=bool(os.environ.get("ANTHROPIC_API_KEY")))
        return

    transport = "headless" if args.mode == "headless" else "sdk"
    jobs = []
    for pair in pairs:
        cache: dict[str, tuple[str, str, dict]] = {}
        for m, c in plan:
            for s in range(1, args.samples + 1):
                if out_path(pair, m, c, s, transport).exists() and not args.redo:
                    continue
                if c not in cache:
                    cache[c] = build_prompts(pair, c, args.context)
                system, user, info = cache[c]
                jobs.append((pair, m, c, s, system, user, info))
    if not jobs:
        print("nothing to do: every result file exists (use --redo to rerun)")
        return
    if args.mode == "headless":
        version = cli_version()
        print(f"{len(jobs)} headless calls through `{CLI}` {version}, concurrency {args.concurrency}")
        with ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as ex:
            list(ex.map(lambda j: call_headless(*j, version), jobs))
        return
    cl = client()
    if args.mode == "batch":
        submit_batch(cl, jobs)
        return
    print(f"{len(jobs)} direct calls")
    for pair, m, c, s, system, user, info in jobs:
        call_direct(cl, pair, m, c, s, system, user, info)


if __name__ == "__main__":
    main()
