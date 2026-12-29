"""Offline unit tests for hard-revisions-v1 multi-year 10-K accounting checks."""

import json
import tempfile
import unittest
from pathlib import Path

from leaderboard import hard_revisions as hr


def synthetic_hard_run(model="claude-opus-5-6", effort="low"):
    by_ticker = {}
    for c in hr.hard_cases():
        by_ticker.setdefault(c["ticker"], []).append(c)
    responses = {}
    for ticker, qs in by_ticker.items():
        obj = {"accessions": qs[0]["accessions"]}
        for q in qs:
            obj[q["id"]] = [q["inputs"], q["unit"], q["value"]]
        responses[ticker] = {
            "prompt_sha256": "a" * 64,
            "old_html_sha256": "b" * 64,
            "new_html_sha256": "c" * 64,
            "total_chars": 700000,
            "at": "2026-12-28T00:00:00+00:00",
            "input_tokens": 240000,
            "output_tokens": 1100,
            "text": json.dumps(obj),
            "finish": "stop",
            "served_model": model,
            "backend": "Anthropic",
        }
    return {
        "protocol": hr.HARD_VERSION,
        "provider": "anthropic",
        "model": model,
        "max_tokens": hr.HARD_LIMIT,
        "declared_access": "paid-api",
        "reasoning_effort": effort,
        "responses": responses,
    }


class HardRevisionsTests(unittest.TestCase):
    def test_40_cases_and_verified_reclassifications(self):
        cases = hr.hard_cases()
        self.assertEqual(len(cases), 40)
        self.assertEqual(len({c["id"] for c in cases}), 40)
        msft_rev = next(c for c in cases if c["id"] == "msft_prior_year_revision_audit")
        self.assertEqual(msft_rev["value"], -13.82)
        tsla_rev = next(c for c in cases if c["id"] == "tsla_prior_year_revision_audit")
        self.assertEqual(tsla_rev["value"], 0.03)
        meta_rev = next(c for c in cases if c["id"] == "meta_prior_year_revision_audit")
        self.assertEqual(meta_rev["value"], 60.92)
        nvda_rev = next(c for c in cases if c["id"] == "nvda_prior_year_revision_audit")
        self.assertEqual(nvda_rev["value"], 0.0)
        amzn_cap = next(c for c in cases if c["id"] == "amzn_cap_return_fcf_3y")
        self.assertEqual(amzn_cap["value"], 0.0)

    def test_score_and_error_attribution(self):
        rec = synthetic_hard_run()
        s = hr.score_hard_run(rec)
        self.assertEqual(s["exact"], 40)
        self.assertEqual(s["inputs"], 40)
        self.assertEqual(s["invalid"], 0)

        msft = json.loads(rec["responses"]["MSFT"]["text"])
        msft["msft_prior_year_revision_audit"][2] = 0.0
        rec["responses"]["MSFT"]["text"] = json.dumps(msft)
        s2 = hr.score_hard_run(rec)
        self.assertEqual(s2["exact"], 39)
        self.assertEqual(s2["value_only_misses"], ["msft_prior_year_revision_audit"])

    def test_build_hard_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            hd = Path(tmp) / "hard_runs"
            hd.mkdir()
            (hd / "anthropic-claude-opus-5-6-low.json").write_text(
                json.dumps(synthetic_hard_run()), encoding="utf-8"
            )
            artifacts = hr.build_hard_artifacts(hard_dir=hd)
            payload = json.loads(artifacts[hr.REPO / "docs/hard-revisions.json"])
            self.assertEqual(payload["questions"], 40)
            self.assertEqual(payload["runs"][0]["exact"], 40)
            self.assertIn("claude-opus-5-6", artifacts[hr.REPO / "docs/hard-revisions.html"])


if __name__ == "__main__":
    unittest.main()
