"""Offline unit tests for the fpa-cross-filing-v1 multi-filing FP&A benchmark."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from leaderboard import fpa_cross_filing as fpa


def synthetic_fpa_run(model="claude-opus-5-6", effort="low"):
    """Build a synthetic 50/50 fpa-cross-filing-v1 run in memory."""
    by_ticker = {}
    for c in fpa.fpa_cases():
        by_ticker.setdefault(c["ticker"], []).append(c)
    responses = {}
    for ticker, qs in by_ticker.items():
        obj = {"accessions": qs[0]["accessions"]}
        for q in qs:
            obj[q["id"]] = [q["inputs"], q["unit"], q["value"]]
        responses[ticker] = {
            "prompt_sha256": "a" * 64,
            "q3_html_sha256": "b" * 64,
            "tenk_html_sha256": "c" * 64,
            "total_chars": 500000,
            "at": "2026-12-28T00:00:00+00:00",
            "input_tokens": 185000,
            "output_tokens": 900,
            "text": json.dumps(obj),
            "finish": "stop",
            "served_model": model,
            "backend": "Anthropic",
        }
    return {
        "protocol": fpa.FPA_VERSION,
        "provider": "anthropic",
        "model": model,
        "max_tokens": fpa.FPA_LIMIT,
        "declared_access": "paid-api",
        "reasoning_effort": effort,
        "responses": responses,
    }


class FpaCrossFilingTests(unittest.TestCase):
    def test_50_cases_and_exact_arithmetic_controls(self):
        cases = fpa.fpa_cases()
        self.assertEqual(len(cases), 50)
        self.assertEqual(len({c["id"] for c in cases}), 50)
        # Verify NVDA Q4 FY25 standalone revenue growth: (39331 - 22103) / 22103 = +77.94%
        nvda_rev = next(c for c in cases if c["id"] == "nvda_q4_rev_growth")
        self.assertEqual(nvda_rev["value"], 77.94)
        # Verify NVDA Q4 CapEx share: (3236 - 2159) / 3236 = 33.28%
        nvda_capex = next(c for c in cases if c["id"] == "nvda_q4_capex_share")
        self.assertEqual(nvda_capex["value"], 33.28)
        # Verify META Operating Lease imputed interest: 5495 / 25729 = 21.36%
        meta_lease = next(c for c in cases if c["id"] == "meta_op_lease_interest_pct")
        self.assertEqual(meta_lease["value"], 21.36)

    def test_score_and_value_only_vs_input_errors(self):
        rec = synthetic_fpa_run()
        scored = fpa.score_fpa_run(rec)
        self.assertEqual(scored["exact"], 50)
        self.assertEqual(scored["inputs"], 50)
        self.assertEqual(scored["value_matches"], 50)
        self.assertEqual(scored["invalid"], 0)

        # Introduce one value-only arithmetic miss and one input-scale miss
        nvda = json.loads(rec["responses"]["NVDA"]["text"])
        nvda["nvda_q4_rev_growth"][2] = 77.95
        nvda["nvda_q4_capex_share"][0] = [3236, 2159]  # unnormalized millions
        rec["responses"]["NVDA"]["text"] = json.dumps(nvda)
        s2 = fpa.score_fpa_run(rec)
        self.assertEqual(s2["exact"], 48)
        self.assertEqual(s2["inputs"], 49)
        self.assertEqual(s2["value_matches"], 49)
        self.assertEqual(s2["value_only_misses"], ["nvda_q4_rev_growth"])

    def test_strict_json_rejects_prose_and_duplicates(self):
        qs = [c for c in fpa.fpa_cases() if c["ticker"] == "NVDA"]
        valid = json.dumps(
            {
                "accessions": qs[0]["accessions"],
                **{q["id"]: [q["inputs"], q["unit"], q["value"]] for q in qs},
            }
        )
        self.assertEqual(len(fpa.unpack_fpa(valid, qs)), 5)
        self.assertEqual(len(fpa.unpack_fpa("```json\n" + valid + "\n```", qs)), 5)
        self.assertEqual(fpa.unpack_fpa("Here are the numbers:\n" + valid, qs), {})
        self.assertEqual(fpa.unpack_fpa('{"accessions":["a","b"],"accessions":["a","b"]}', qs), {})

    @patch("leaderboard.fpa_cross_filing.request")
    def test_anthropic_fpa_chat_strips_thinking_and_honors_effort(self, mock_req):
        mock_req.return_value = {
            "id": "msg_private",
            "model": "claude-opus-5-6",
            "stop_reason": "end_turn",
            "content": [
                {"type": "thinking", "thinking": "private chain"},
                {"type": "text", "text": '{"accessions":["a","b"]}'},
            ],
            "usage": {"input_tokens": 170000, "output_tokens": 600},
        }
        out = fpa.anthropic_fpa_chat(
            "claude-opus-5-6", "prompt", ("url", "sk-test"), effort="medium"
        )
        self.assertEqual(mock_req.call_args.args[1]["output_config"], {"effort": "medium"})
        self.assertEqual(out["text"], '{"accessions":["a","b"]}')
        self.assertNotIn("private chain", json.dumps(out))

    def test_build_fpa_artifacts_generates_json_and_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            fpa_dir = Path(tmp) / "fpa_runs"
            fpa_dir.mkdir()
            (fpa_dir / "anthropic-claude-opus-5-6-low.json").write_text(
                json.dumps(synthetic_fpa_run("claude-opus-5-6", "low")), encoding="utf-8"
            )
            artifacts = fpa.build_fpa_artifacts(fpa_dir=fpa_dir)
            payload = json.loads(artifacts[fpa.REPO / "docs/fpa-cross-filing.json"])
            self.assertEqual(payload["questions"], 50)
            self.assertEqual(payload["runs"][0]["exact"], 50)
            self.assertIn("claude-opus-5-6", artifacts[fpa.REPO / "docs/fpa-cross-filing.html"])


if __name__ == "__main__":
    unittest.main()
