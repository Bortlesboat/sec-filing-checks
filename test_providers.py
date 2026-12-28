"""Offline checks of account-based routes and community run submissions."""

import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from leaderboard import build, run
from leaderboard.protocol import LIMIT, SYSTEM, TEMPERATURE, packets
from leaderboard.providers import ANTHROPIC_TEMPERATURE_MODELS, ANTHROPIC_VERSION, HOSTED
from leaderboard.score import load_run, score
from test_leaderboard import control


def completion(model, text="{}"):
    return {
        "id": "private-id",
        "model": model,
        "choices": [
            {"message": {"content": text, "reasoning": "private-thought"}, "finish_reason": "stop"}
        ],
    }


def anthropic_completion(model, text="{}", stop_reason="end_turn"):
    return {
        "id": "msg_private",
        "type": "message",
        "role": "assistant",
        "model": model,
        "stop_reason": stop_reason,
        "content": [{"type": "text", "text": text}],
    }


class HostedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "submission.json"
        self.out = io.StringIO()
        self.http = self.start(patch.object(run, "request"))
        self.start(patch.object(run.time, "sleep"))
        self.start(patch.dict(os.environ, {}, clear=True))
        self.start(redirect_stdout(self.out))

    def start(self, context):
        value = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        return value

    def cli(self, *args):
        with patch.object(sys, "argv", ["leaderboard.run", *args]):
            run.main()

    def test_catalog_and_plans_need_no_key_or_network(self):
        self.cli("--list-hosted")
        routes = json.loads(self.out.getvalue())
        self.assertEqual(
            set(routes), {"--anthropic", "--cloudflare", "--gemini", "--groq", "--cerebras"}
        )
        for flag, info in routes.items():
            for model in info["models"]:
                result = io.StringIO()
                with redirect_stdout(result):
                    self.cli(flag, model, "--plan")
                plan = json.loads(result.getvalue())
                self.assertEqual(plan["requests"], 23)
                self.assertEqual(plan["max_output_tokens"], 35328)
                self.assertEqual(plan["requires"], info["requires"])
                self.assertIn("offline", plan["check"])
        self.http.assert_not_called()

    def test_require_exact_route_and_account_opt_in(self):
        for provider, spec in HOSTED.items():
            model = next(iter(spec.models))
            with self.subTest(provider=provider):
                with self.assertRaises(ValueError):
                    run.collect(provider, model + "-latest", None, plan=True)
                with self.assertRaises(ValueError):
                    run.collect(provider, model, self.path, confirmation=spec.access)
                with patch.dict(
                    os.environ, {spec.key_env: "fixture", "CLOUDFLARE_ACCOUNT_ID": "a" * 32}
                ):
                    for bad in (None, "free-tier" if spec.access == "trial" else "trial"):
                        with self.assertRaises(ValueError):
                            run.collect(provider, model, self.path, confirmation=bad)
        with (
            patch.dict(
                os.environ,
                {"CLOUDFLARE_API_TOKEN": "fixture", "CLOUDFLARE_ACCOUNT_ID": "../invalid"},
            ),
            self.assertRaises(ValueError),
        ):
            HOSTED["cloudflare"].connection("free-tier")
        self.http.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_every_route_runs_from_prompt_through_score(self):
        responses = control()["responses"]
        prompts = packets()
        answer_for = {batch["prompt"]: responses[acc]["text"] for acc, batch in prompts.items()}
        endpoints = {
            "anthropic": "https://api.anthropic.com/v1/messages",
            "cloudflare": "https://api.cloudflare.com/client/v4/accounts/"
            + ("a" * 32)
            + "/ai/v1/chat/completions",
            "groq": "https://api.groq.com/openai/v1/chat/completions",
            "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            "cerebras": "https://api.cerebras.ai/v1/chat/completions",
        }
        for provider, spec in HOSTED.items():
            for i, (model, effort) in enumerate(spec.models.items()):
                path = self.path.parent / f"{provider}-{i}.json"
                token = "fixture-" + provider
                served = "models/" + model if provider == "gemini" else model
                self.http.reset_mock()
                if provider == "anthropic":
                    self.http.side_effect = [
                        anthropic_completion(served, answer) for answer in answer_for.values()
                    ]
                else:
                    self.http.side_effect = [
                        completion(served, answer) for answer in answer_for.values()
                    ]
                env = {
                    spec.key_env: token,
                    "CLOUDFLARE_ACCOUNT_ID": "a" * 32,
                    "OPENROUTER_API_KEY": "wrong",
                }
                with self.subTest(model=model), patch.dict(os.environ, env):
                    self.cli(
                        "--" + provider,
                        model,
                        "--out",
                        str(path),
                        "--confirm-" + spec.access,
                        "--contributor",
                        "example-contributor",
                    )
                    for call, prompt in zip(self.http.call_args_list, answer_for, strict=True):
                        if provider == "anthropic":
                            url, body, key, extra_headers = call.args
                            self.assertEqual(url, endpoints[provider])
                            self.assertIsNone(key)
                            self.assertEqual(
                                extra_headers,
                                {"x-api-key": token, "anthropic-version": ANTHROPIC_VERSION},
                            )
                            expected_body = {
                                "model": model,
                                "system": SYSTEM,
                                "messages": [{"role": "user", "content": prompt}],
                                "max_tokens": LIMIT,
                                "thinking": {"type": "disabled"}
                                if effort == "none"
                                else {"type": "adaptive"},
                            }
                            if model in ANTHROPIC_TEMPERATURE_MODELS:
                                expected_body["temperature"] = TEMPERATURE
                            if effort != "none":
                                expected_body["output_config"] = {"effort": effort}
                            self.assertEqual(body, expected_body)
                        else:
                            url, body, key = call.args
                            self.assertEqual(url, endpoints[provider])
                            self.assertEqual(key, token)
                            expected = {
                                "model": model,
                                "stream": False,
                                "temperature": TEMPERATURE,
                                "messages": [
                                    {"role": "system", "content": SYSTEM},
                                    {"role": "user", "content": prompt},
                                ],
                            }
                            cap = (
                                "max_completion_tokens"
                                if provider in ("groq", "cerebras")
                                else "max_tokens"
                            )
                            expected[cap] = LIMIT
                            if provider != "cloudflare":
                                expected["reasoning_effort"] = effort
                            if provider == "groq":
                                expected["include_reasoning"] = False
                            if provider == "cerebras" and effort == "low":
                                expected["reasoning_format"] = "parsed"
                            self.assertEqual(body, expected)
                    record = load_run(path)
                    self.assertEqual(score(record)["exact"], 100)
                    self.assertEqual(record["contributor"], "example-contributor")
                    public = path.read_text(encoding="utf-8") + self.out.getvalue()
                    for private in (
                        token,
                        "private-id",
                        "msg_private",
                        "private-thought",
                        "a" * 32,
                        "cost_usd",
                    ):
                        self.assertNotIn(private, public)

    def test_wrong_model_private_reasoning_and_cost_are_rejected(self):
        name = "qwen/qwen3.8-27b"
        for bad in (
            completion("different"),
            completion(name, "<think>private</think>"),
            dict(completion(name), usage={"cost": "0.001"}),
            dict(completion(name), cost_usd="unknown"),
            dict(completion(name), choices=[]),
        ):
            self.http.return_value = bad
            with self.assertRaises(ValueError):
                run.account_chat("groq", name, "prompt", ("test", "fixture"))
        for bad_ant in (
            anthropic_completion("different"),
            {
                **anthropic_completion("claude-haiku-5-5"),
                "content": [{"type": "thinking", "thinking": "private"}],
            },
            anthropic_completion("claude-sonnet-5-6", "<think>private</think>"),
            anthropic_completion("claude-sonnet-5-6", "{}", stop_reason="tool_use"),
        ):
            self.http.return_value = bad_ant
            target_model = (
                "claude-haiku-5-5"
                if bad_ant.get("model") == "claude-haiku-5-5"
                else "claude-sonnet-5-6"
            )
            with self.assertRaises(ValueError):
                run.account_chat("anthropic", target_model, "prompt", ("test", "fixture"))
        # Adaptive thinking blocks on low-effort Claude 5.6 models are stripped, never saved.
        self.http.return_value = {
            **anthropic_completion("claude-sonnet-5-6"),
            "content": [
                {"type": "thinking", "thinking": "private-chain"},
                {"type": "text", "text": "{}"},
            ],
        }
        cleaned = run.account_chat("anthropic", "claude-sonnet-5-6", "prompt", ("test", "fixture"))
        self.assertEqual(cleaned["text"], "{}")
        self.assertNotIn("private-chain", json.dumps(cleaned))

    def test_quota_stop_and_safe_resume(self):
        model = "gemini-3.1-flash-lite"
        os.environ["GEMINI_API_KEY"] = "local-only"
        args = ["--gemini", model, "--confirm-free-tier", "--out", str(self.path)]
        error = urllib.error.HTTPError(
            "https://example.org",
            429,
            "private",
            {"Retry-After": "60"},
            io.BytesIO(b'{"error":{"code":"private-id"}}'),
        )
        self.http.side_effect = [completion(model, "bad answer"), error]
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit):
            self.cli(*args)
        self.assertIn("429", err.getvalue())
        self.assertIn("60 seconds", err.getvalue())
        self.assertNotIn("private", err.getvalue())
        first = load_run(self.path)
        self.assertEqual(len(first["responses"]), 1)
        self.http.reset_mock(side_effect=True)
        for mutation in (
            "declared_access",
            "reasoning_effort",
            "served_model",
            "backend",
            "prompt_sha256",
        ):
            changed = json.loads(json.dumps(first))
            item = changed if mutation in changed else next(iter(changed["responses"].values()))
            item[mutation] = "different"
            self.path.write_text(json.dumps(changed), encoding="utf8")
            with self.assertRaises(ValueError):
                run.collect("gemini", model, self.path, resume=True, confirmation="free-tier")
        self.http.assert_not_called()
        self.path.write_text(json.dumps(first), encoding="utf8")
        self.http.return_value = completion(model)
        self.cli(*args, "--resume")
        self.assertEqual(self.http.call_count, 22)
        self.assertEqual(
            next(iter(load_run(self.path)["responses"].values()))["text"], "bad answer"
        )


class PublicationTests(unittest.TestCase):
    def test_invalid_contributor(self):
        for handle in ("-invalid", "name--here", "@example", "x](url)", "a" * 40, "x\n"):
            with self.assertRaises(ValueError):
                score(dict(control(), contributor=handle))

    def test_replications_require_a_matching_primary_and_keep_its_rank(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(build, "ROOT", Path(tmp)):
            primary = Path(tmp) / "runs"
            reruns = Path(tmp) / "replications"
            primary.mkdir()
            reruns.mkdir()
            record = control()
            (primary / "first.json").write_text(json.dumps(record), encoding="utf8")
            replica = reruns / "second.json"
            replica.write_text(json.dumps(record), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "Copied"):
                build.results()
            record["digest"] = "b" * 64
            replica.write_text(json.dumps(record), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "No matching"):
                build.results()
            record["digest"] = "a" * 64
            record["contributor"] = "example-researcher"
            next(iter(record["responses"].values()))["text"] = "{}"
            replica.write_text(json.dumps(record), encoding="utf8")
            rows = build.results()
            self.assertEqual(len(rows), 1)
            board = build.summary(rows)["runs"][0]
            self.assertEqual(board["exact"], 100)
            self.assertLess(board["replications"][0]["exact"], 100)
            self.assertIn("https://github.com/example-researcher", build.markdown(rows))
            self.assertIn("leaderboard/replications/second.json", build.markdown(rows))
