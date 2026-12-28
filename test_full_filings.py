"""Offline unit tests for the full-filings-v1 raw SEC HTML benchmark track."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from leaderboard import full_filings
from sec_filing_checks import answers


def synthetic_raw_run(model="claude-opus-5-6"):
    """Build a synthetic 100/100 full-filings-v1 run in memory without network calls."""
    key = answers()
    groups = full_filings.filing_groups()
    responses = {}
    for acc, info in groups.items():
        obj = {"accession": acc}
        for q in info["questions"]:
            a = key[q["id"]]
            val = None
            if a["status"] == "ok":
                val = [
                    a["periods"],
                    [a["inputs"][k] for k in q["input_keys"]],
                    a["unit"],
                    a["value"],
                ]
                if "basis" in a:
                    val.append(a["basis"])
            obj[q["id"]] = val
        responses[acc] = {
            "prompt_sha256": "a" * 64,
            "html_sha256": "b" * 64,
            "filing_chars": 50000,
            "at": "2026-12-28T00:00:00+00:00",
            "input_tokens": 12000,
            "output_tokens": 250,
            "text": json.dumps(obj),
            "finish": "stop",
            "served_model": model,
            "backend": "Anthropic",
        }
    return {
        "protocol": full_filings.RAW_VERSION,
        "provider": "anthropic",
        "model": model,
        "max_tokens": full_filings.RAW_LIMIT,
        "declared_access": "paid-api",
        "reasoning_effort": "low",
        "responses": responses,
    }


class FullFilingsTests(unittest.TestCase):
    def test_html_parser_preserves_currency_and_table_rows(self):
        sample = """
        <html><head><title>Ignored</title><style>.x{color:red}</style></head>
        <body>
          <ix:header><ix:hidden>999999</ix:hidden></ix:header>
          <!-- comment -->
          <table>
            <tr><th>Metric</th><th>2024</th><th>2025</th></tr>
            <tr><td>Revenue</td><td>$</td><td>60,922</td><td>$</td><td>130,497</td></tr>
            <tr><td>Loss</td><td>(</td><td>161,662</td><td>)</td><td>2,500</td></tr>
          </table>
        </body></html>
        """
        parsed = full_filings.parse_filing_html(sample)
        self.assertNotIn("Ignored", parsed)
        self.assertNotIn("999999", parsed)
        self.assertIn("Revenue | $60,922 | $130,497", parsed)
        self.assertIn("Loss | (161,662) | 2,500", parsed)

    def test_score_and_validate_synthetic_raw_run(self):
        rec = synthetic_raw_run()
        scored = full_filings.score_raw_run(rec)
        self.assertEqual(scored["exact"], 100)
        self.assertEqual(scored["evidence"], 98)
        self.assertEqual(scored["value_matches"], 98)
        self.assertEqual(scored["cutoffs"], 2)
        self.assertEqual(scored["invalid"], 0)
        self.assertEqual(scored["input_tokens"], 23 * 12000)

    def test_rejects_bad_metadata_or_incomplete_filings(self):
        rec = synthetic_raw_run()
        rec["responses"].popitem()
        with self.assertRaises(ValueError):
            full_filings.validate_raw_run(rec)
        rec = synthetic_raw_run()
        next(iter(rec["responses"].values()))["request_id"] = "req_private"
        with self.assertRaises(ValueError):
            full_filings.validate_raw_run(rec)

    @patch("leaderboard.full_filings.request")
    def test_anthropic_raw_chat_strips_thinking(self, mock_req):
        mock_req.return_value = {
            "id": "msg_private",
            "model": "claude-opus-5-6",
            "stop_reason": "end_turn",
            "content": [
                {"type": "thinking", "thinking": "secret chain"},
                {"type": "text", "text": '{"accession":"x"}'},
            ],
            "usage": {"input_tokens": 90000, "output_tokens": 410},
        }
        out = full_filings.anthropic_raw_chat("claude-opus-5-6", "prompt", ("url", "sk-test"))
        self.assertEqual(out["text"], '{"accession":"x"}')
        self.assertEqual(out["input_tokens"], 90000)
        self.assertEqual(out["output_tokens"], 410)
        self.assertNotIn("secret chain", json.dumps(out))
        self.assertNotIn("sk-test", json.dumps(out))

    def test_build_raw_artifacts_generates_json_and_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw_dir = Path(tmp) / "raw_runs"
            raw_dir.mkdir()
            (raw_dir / "anthropic-claude-opus-5-6.json").write_text(
                json.dumps(synthetic_raw_run()), encoding="utf-8"
            )
            tables_dir = Path(tmp) / "runs"
            tables_dir.mkdir()
            artifacts = full_filings.build_raw_artifacts(
                raw_dir=raw_dir, tables_runs_dir=tables_dir
            )
            json_out = json.loads(artifacts[full_filings.REPO / "docs/full-filings.json"])
            self.assertEqual(len(json_out["runs"]), 1)
            self.assertEqual(json_out["runs"][0]["raw_exact"], 100)
            self.assertIn(
                "claude-opus-5-6", artifacts[full_filings.REPO / "docs/full-filings.html"]
            )


if __name__ == "__main__":
    unittest.main()
