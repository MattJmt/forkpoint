"""The headless transport of scripts/baseline.py: parsing `claude -p --output-format json` results.

Fixtures only; no CLI or model is run here.
"""
from __future__ import annotations

import importlib.util
import json
import unittest

from forkpoint.runs import REPO

import sys

spec = importlib.util.spec_from_file_location("baseline", REPO / "scripts" / "baseline.py")
baseline = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = baseline          # dataclasses resolve annotations through sys.modules
spec.loader.exec_module(baseline)

ANSWER = {"candidates": [{"step": 12, "cause": "wrong fix", "reason": "r1"},
                         {"step": 20, "cause": "tests misread or not run", "reason": "r2"},
                         {"step": 3, "cause": "wrong localization", "reason": "r3"}]}

SUCCESS = {"type": "result", "subtype": "success", "is_error": False, "duration_ms": 9000, "duration_api_ms": 8500,
           "num_turns": 1, "result": json.dumps(ANSWER), "structured_output": ANSWER, "stop_reason": "end_turn",
           "total_cost_usd": 0.0123,
           "usage": {"input_tokens": 1500, "cache_creation_input_tokens": 20000, "cache_read_input_tokens": 0,
                     "output_tokens": 400},
           # the CLI's own side call (its default small model, the prompt as input, a few output tokens)
           "modelUsage": {"claude-haiku-4-5-20251001": {"inputTokens": 21000, "outputTokens": 15, "costUSD": 0.021},
                          "claude-haiku-5-5": {"inputTokens": 1500, "outputTokens": 400, "costUSD": 0.0123,
                                               "cacheCreationInputTokens": 20000}}}


class ParseCliOutput(unittest.TestCase):
    def test_success(self):
        r = baseline.parse_cli_output(json.dumps(SUCCESS), "", 0)
        self.assertEqual(r.transport, "headless")
        self.assertEqual(r.error, "")
        self.assertEqual((r.input_tokens, r.cache_creation_tokens, r.cache_read_tokens, r.output_tokens),
                         (1500, 20000, 0, 400))
        self.assertEqual(r.cost_cli_usd, 0.0123)
        self.assertEqual(r.stop_reason, "end_turn")
        self.assertEqual(r.model_used, "claude-haiku-5-5")          # the answering model, not the side call
        self.assertEqual(list(r.extra["side_calls"]), ["claude-haiku-4-5-20251001"])
        self.assertEqual(json.loads(r.answer_text), ANSWER)
        parsed, problem = baseline.parse_answer(r.answer_text, 30)
        self.assertEqual(problem, "")
        self.assertEqual([c["step"] for c in parsed["candidates"]], [12, 20, 3])
        self.assertFalse(r.extra["rate_limited"])

    def test_warning_on_stderr_is_kept_and_not_an_error(self):
        err = '[claude-code:unrecognized_model] {"model":"claude-haiku-5-5","note":"not in the local table"}\n'
        r = baseline.parse_cli_output(json.dumps(SUCCESS) + "\n", err, 0)
        self.assertEqual(r.error, "")
        self.assertIn("unrecognized_model", r.stderr)
        self.assertIsNotNone(r.answer_text)

    def test_failures(self):
        # non-zero exit, no JSON
        r = baseline.parse_cli_output("", "Error: something broke\n", 1)
        self.assertTrue(r.error.startswith("exit 1, no JSON"))
        self.assertIn("something broke", r.error)
        self.assertFalse(r.extra["rate_limited"])
        # JSON, but an error result
        bad = dict(SUCCESS, is_error=True, subtype="error_during_execution", result="API Error: 529 overloaded")
        bad.pop("structured_output")
        r = baseline.parse_cli_output(json.dumps(bad), "", 1)
        self.assertIn("error_during_execution", r.error)
        self.assertTrue(r.extra["rate_limited"])          # 529 / overloaded -> worth a retry
        self.assertIsNone(r.answer_text)
        # success without structured output
        no_schema = dict(SUCCESS)
        no_schema.pop("structured_output")
        r = baseline.parse_cli_output(json.dumps(no_schema), "", 0)
        self.assertIn("no structured_output", r.error)
        # rate limit text on stderr with no JSON
        r = baseline.parse_cli_output("", "You have hit your usage limit. Try again later.", 1)
        self.assertTrue(r.extra["rate_limited"])

    def test_json_with_stray_lines_around_it(self):
        r = baseline.parse_cli_output("warming up\n" + json.dumps(SUCCESS) + "\nbye\n", "", 0)
        self.assertEqual(r.error, "")
        self.assertEqual(r.stop_reason, "end_turn")

    def test_command_shape_and_paths(self):
        cmd = baseline.headless_command("claude-haiku-5-5", "SYS")
        self.assertEqual(cmd[:4], ["claude", "-p", "--model", "claude-haiku-5-5"])
        for flag in ("--tools", "--no-session-persistence", "--output-format", "--json-schema", "--system-prompt",
                     "--effort"):
            self.assertIn(flag, cmd)
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertEqual(cmd[cmd.index("--effort") + 1], "high")
        self.assertNotIn("--fallback-model", cmd)
        self.assertNotIn("--append-system-prompt", cmd)
        self.assertNotIn("--bare", cmd)
        p = type("P", (), {"id": "x"})()
        self.assertTrue(str(baseline.out_path(p, "haiku", "B3", 1, "headless")).endswith("haiku_B3_1.headless.json"))
        self.assertTrue(str(baseline.out_path(p, "haiku", "B3", 1, "sdk")).endswith("haiku_B3_1.json"))
        self.assertIn("transport", baseline.CSV_FIELDS)


if __name__ == "__main__":
    unittest.main()
