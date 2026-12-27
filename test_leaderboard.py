"""Offline controls for the leaderboard. Never send test data to a model."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from leaderboard import build, run
from leaderboard.protocol import VERSION, packets
from leaderboard.score import load_run, public_response, score, unpack
from sec_filing_checks import answers


def control():
    """Construct a decoder positive control in memory. No test run is published."""
    key = answers()
    responses = {}
    for acc, batch in packets().items():
        obj = {"accession": acc}
        for q in batch["questions"]:
            a = key[q["id"]]
            value = None
            if a["status"] == "ok":
                value = [
                    a["periods"],
                    [a["inputs"][i] for i in q["input_keys"]],
                    a["unit"],
                    a["value"],
                ]
                if "basis" in a:
                    value.append(a["basis"])
            obj[q["id"]] = value
        responses[acc] = {
            "prompt_sha256": batch["sha256"],
            "text": json.dumps(obj),
            "finish": "stop",
            "at": "2026-12-26T00:00:00+00:00",
        }
    return {
        "model": "control",
        "provider": "ollama",
        "digest": "a" * 64,
        "runtime": "test",
        "protocol": VERSION,
        "quantization": "test",
        "responses": responses,
    }


class Checks(unittest.TestCase):
    def test_controls(self):
        record = control()
        result = score(record)
        self.assertEqual(len(record["responses"]), 23)
        self.assertEqual(result["exact"], 100)
        self.assertEqual(result["evidence"], 98)
        self.assertEqual(result["value_matches"], 98)
        self.assertEqual(result["cutoffs"], 2)
        for item in record["responses"].values():
            item["text"] = "{}"
        self.assertEqual(score(record)["exact"], 0)

    def test_evidence_and_result_are_independent(self):
        record = control()
        row = record["responses"]["0001193125-26-450174"]
        obj = json.loads(row["text"])
        obj["purr"][1][-1] = 277_008_716
        obj["purr_inflows"][3] = -1
        obj["purr_20261104"] = obj["purr"]
        row["text"] = json.dumps(obj)
        result = score(record)
        self.assertEqual(result["exact"], 97)
        self.assertEqual(result["errors"]["purr"], ["inputs.current_shares"])
        self.assertEqual(result["value_only_misses"], ["purr_inflows"])
        self.assertEqual(result["evidence"], 97)
        self.assertEqual(result["value_matches"], 97)
        self.assertEqual(result["cutoffs"], 1)

    def test_partial_and_changed_runs_are_rejected(self):
        for mutate in ("remove", "add", "prompt", "time", "provider"):
            record = control()
            replies = record["responses"]
            row = next(iter(replies.values()))
            if mutate == "remove":
                replies.popitem()
            elif mutate == "add":
                replies["extra"] = row
            elif mutate == "prompt":
                row["prompt_sha256"] = "changed"
            elif mutate == "time":
                row["at"] = "2026-02-05"
            else:
                record["provider"] = "unknown"
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                score(record)

    def test_no_repair_or_selection(self):
        qs = [{"id": "a", "category": "statements", "input_keys": ["x", "y"]}]
        valid = '{"accession":"a","a":[["2026-01-01"],[1,2],"pct",50]}'
        for text in (
            "",
            "null",
            "[]",
            valid + valid,
            valid + " commentary",
            '{"a":null,"a":null}',
            '{"a":null,"wrong":42}',
            valid.replace("[1,2]", "[1]"),
            valid.replace("50", "NaN"),
        ):
            self.assertEqual(unpack(text, qs), {})
        self.assertEqual(
            unpack("\x60\x60\x60json\n" + valid + "\n\x60\x60\x60", qs), unpack(valid, qs)
        )
        self.assertEqual(unpack(valid, qs)["a"]["inputs"], {"x": 1, "y": 2})

    def test_private_chat_can_be_scored_but_not_ranked(self):
        record = {
            "protocol": VERSION,
            "model": "private-chat",
            "provider": "manual",
            "responses": control()["responses"],
        }
        for row in record["responses"].values():
            row.update(finish="manual", at="2026-12-26T12:34:56.789Z")
        self.assertEqual(score(record)["exact"], 100)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "runs").mkdir()
            (root / "runs" / "chat.json").write_text(json.dumps(record), encoding="utf-8")
            with (
                patch.object(build, "ROOT", root),
                self.assertRaisesRegex(ValueError, "Manual chat"),
            ):
                build.results()

    def test_truncated_text_is_omitted_without_changing_scores(self):
        record = control()
        acc = next(iter(record["responses"]))
        qs = packets()[acc]["questions"]
        row = record["responses"][acc]
        row["finish"] = "length"
        self.assertEqual(public_response(row, qs), row)
        row["text"] = '{"accession":"incomplete'
        before = score(record)
        receipt = public_response(row, qs)
        self.assertEqual(receipt["text"], "")
        self.assertEqual(len(receipt["omitted_sha256"]), 64)
        record["responses"][acc] = receipt
        self.assertEqual(score(record), before)
        receipt["finish"] = "stop"
        with self.assertRaises(ValueError):
            score(record)

    def test_reject_unexpected_private_metadata(self):
        record = control()
        next(iter(record["responses"].values()))["request_id"] = "example"
        with self.assertRaisesRegex(ValueError, "Unexpected receipt"):
            score(record)

    def test_published_runs_cover_all_questions(self):
        summary = build.summary(build.results())
        self.assertEqual(summary["questions"], 100)
        self.assertEqual(summary["filings"], 23)
        for entry in summary["runs"]:
            self.assertEqual(entry["exact"], sum(entry["exact_by_category"].values()))
            self.assertEqual(
                entry["inputs"] + entry["cutoffs"], entry["exact"] + entry["only_value_missed"]
            )
        files = sorted((Path(__file__).parent / "leaderboard" / "runs").glob("*.json"))
        self.assertEqual(len(summary["runs"]), len(files))
        self.assertTrue(files)
        for path in files:
            record = load_run(path)
            result = score(record)
            self.assertEqual(sum(result["by_type"].values()), result["exact"])
            self.assertEqual(len(result["errors"]) + result["exact"], 100)
            self.assertEqual(
                result["evidence"] + result["cutoffs"],
                result["exact"] + len(result["value_only_misses"]),
            )


class TransportTests(unittest.TestCase):
    model = "example/model-1:free"

    def entry(self):
        return {"id": self.model, "pricing": {"prompt": "0", "completion": "0"}}

    def test_free_variants_only(self):
        run.require_free(self.model, [self.entry()])
        for model in ("openrouter/free", "~vendor/other:free", "example/model-1", "x/latest:free"):
            with self.assertRaises(ValueError):
                run.require_free(model, [{"id": model, "pricing": self.entry()["pricing"]}])
        for pricing in (
            {},
            {"completion": "0"},
            {"prompt": "0", "completion": "1e-9"},
            {"prompt": "0", "completion": "0", "request": "0.01"},
            {"prompt": None, "completion": "0"},
        ):
            with self.assertRaises(ValueError):
                run.require_free(self.model, [{"id": self.model, "pricing": pricing}])

    @patch("leaderboard.run.request")
    def test_required_reasoning_is_pinned_and_private(self, http):
        for model, level in (
            ("recursive/flint-v1.1:free", "required"),
            ("liquid/lfm-3-1.7b:free", "required"),
            ("prime-intellect/intellect-4:free", "low"),
            ("z-ai/glm-5.3:free", "low"),
        ):
            with self.subTest(model=model):
                capabilities = {"mandatory": True}
                if level == "low":
                    capabilities["supported_efforts"] = ["max", "high", "low"]
                entry = dict(self.entry(), id=model, reasoning=capabilities)
                message = {"content": None, "reasoning": "private", "reasoning_details": [{}]}
                response = {
                    "model": model,
                    "provider": "mock",
                    "usage": {"cost": 0},
                    "choices": [{"message": message, "finish_reason": "length"}],
                }
                http.side_effect = [{"data": [entry]}, response]
                receipt = run.hosted(model, "prompt", "dummy")
                body = http.call_args.args[1]
                expected = {"effort": "low"} if level == "low" else {"enabled": True}
                self.assertEqual(body["reasoning"], {**expected, "exclude": True})
                self.assertEqual(body["max_tokens"], 1536)
                self.assertEqual(receipt["text"], "")
                self.assertEqual(receipt["finish"], "length")
                self.assertNotIn("private", json.dumps(receipt))
                self.assertEqual(run.openrouter_settings(model), {"reasoning_effort": level})
                message["content"] = "<think>private</think>"
                http.side_effect = [{"data": [entry]}, response]
                with self.assertRaisesRegex(ValueError, "private reasoning"):
                    run.hosted(model, "prompt", "dummy")

    @patch("leaderboard.run.request")
    def test_reasoning_drift_stops_before_inference(self, http):
        for model, capabilities in (
            (self.model, {"mandatory": True}),
            ("recursive/flint-v1.1:free", {"mandatory": False}),
            ("z-ai/glm-5.3:free", {"mandatory": True, "supported_efforts": ["high"]}),
        ):
            http.reset_mock()
            http.return_value = {"data": [dict(self.entry(), id=model, reasoning=capabilities)]}
            with self.assertRaisesRegex(ValueError, "reasoning"):
                run.hosted(model, "prompt", "dummy")
            http.assert_called_once_with(run.OPENROUTER + "models")

    @patch("leaderboard.run.request")
    def test_reasoning_run_cannot_change_settings_on_resume(self, http):
        model = "z-ai/glm-5.3:free"
        capabilities = {"mandatory": True, "supported_efforts": ["low", "high"]}
        catalog = {"data": [dict(self.entry(), id=model, reasoning=capabilities)]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.json"
            http.side_effect = [catalog, catalog, OSError("interrupted")]
            with self.assertRaises(OSError):
                run.collect("openrouter", model, path, key="dummy")
            data = load_run(path)
            self.assertEqual(data["reasoning_effort"], "low")
            for update in ("high", None):
                if update:
                    data["reasoning_effort"] = update
                else:
                    del data["reasoning_effort"]
                path.write_text(json.dumps(data), encoding="utf-8")
                http.side_effect = [catalog]
                with self.assertRaisesRegex(ValueError, "settings differ"):
                    run.collect("openrouter", model, path, key="dummy", resume=True)
                with self.assertRaisesRegex(ValueError, "reasoning setting"):
                    score(data)

    def test_reasoning_label_survives_scoring_and_publication(self):
        model = "liquid/lfm-3-1.7b:free"
        record = {
            "protocol": VERSION,
            "model": model,
            "provider": "openrouter",
            "reasoning_effort": "required",
            "responses": control()["responses"],
        }
        for row in record["responses"].values():
            row.update(backend="mock", served_model=model, cost_usd=0)
        acc = next(iter(record["responses"]))
        record["responses"][acc].update(text="", finish="length")
        with tempfile.TemporaryDirectory() as tmp, patch.object(build, "ROOT", Path(tmp)):
            folder = Path(tmp) / "runs"
            folder.mkdir()
            (folder / "test.json").write_text(json.dumps(record), encoding="utf-8")
            rows = build.results()
            self.assertIn("OpenRouter · required reasoning", build.markdown(rows))
            result = build.summary(rows)["runs"][0]
            self.assertEqual(result["reasoning_effort"], "required")
            self.assertEqual(result["empty_at_limit"], 1)
            self.assertIn("Empty at token limit on 1/23 filings", build.markdown(rows))
            missed = len(packets()[acc]["questions"])
            self.assertEqual(result["invalid"], missed)
            self.assertEqual(result["exact"], 100 - missed)
            record["responses"][acc]["omitted_sha256"] = "a" * 64
            (folder / "test.json").write_text(json.dumps(record), encoding="utf-8")
            self.assertNotIn("empty_at_limit", build.summary(build.results())["runs"][0])

    @patch("leaderboard.run.request")
    def test_no_fallback_or_charge(self, http):
        response = {
            "model": self.model,
            "provider": "mock",
            "usage": {"cost": 0},
            "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
        }
        for usage in ({"cost": 1}, {}, {"cost": 0}):
            http.side_effect = [{"data": [self.entry()]}, dict(response, usage=usage)]
            if usage.get("cost") == 0:
                self.assertEqual(run.hosted(self.model, "prompt", "dummy")["cost_usd"], 0)
            else:
                with self.assertRaises(ValueError):
                    run.hosted(self.model, "prompt", "dummy")
            guard = http.call_args.args[1]["provider"]
            self.assertEqual(
                http.call_args.args[1]["reasoning"], {"enabled": False, "exclude": True}
            )
            self.assertFalse(guard["allow_fallbacks"])
            self.assertEqual(guard["max_price"], {"prompt": 0, "completion": 0, "request": 0})

    @patch("leaderboard.run.request")
    def test_reject_cloud_and_substitution(self, http):
        with self.assertRaises(ValueError):
            run.installed_model("model:cloud")
        http.assert_not_called()
        http.side_effect = [{"models": [{"name": "alias"}]}, {"remote_host": "remote"}]
        with self.assertRaises(ValueError):
            run.installed_model("alias")
        http.side_effect = [{"model": "wrong"}]
        with self.assertRaises(ValueError):
            run.horde("model", "prompt")
        self.assertEqual(len(http.call_args.args), 2)
        http.side_effect = [{"model": "model", "x_horde": {"context_adjustments": ["changed"]}}]
        with self.assertRaises(ValueError):
            run.horde("model", "prompt")

    @patch(
        "leaderboard.run.installed_model",
        return_value={"runtime": "test", "digest": "a" * 64, "quantization": "test"},
    )
    @patch("leaderboard.run.local")
    def test_resume_does_not_reroll(self, local, installed):
        first = {"text": "malformed output", "finish": "stop"}
        local.side_effect = [first, TimeoutError()]
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "submission.json"
            with self.assertRaises(TimeoutError):
                run.collect("ollama", "test", path)
            self.assertEqual(len(load_run(path)["responses"]), 1)
            with self.assertRaises(FileExistsError):
                run.collect("ollama", "test", path)
            with self.assertRaises(ValueError):
                run.collect("ollama", "other", path, resume=True)
            local.side_effect = None
            local.return_value = {"text": "{}", "finish": "stop"}
            with patch("builtins.print"):
                run.collect("ollama", "test", path, resume=True)
            replies = load_run(path)["responses"]
            self.assertEqual(len(replies), 23)
            self.assertEqual(next(iter(replies.values()))["text"], first["text"])
            self.assertEqual(local.call_count, 24)
