"""Public filing reconciliations, grading controls and end-to-end CLI tests."""

import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from sec_filing_checks import CASES, answers, grade, parse_predictions, questions, report, select
from sec_filing_checks.catalog import read_rows
from sec_filing_checks.grader import calculate

ROOT = Path(__file__).resolve().parent


class FilingChecks(unittest.TestCase):
    def setUp(self):
        self.results = answers()

    def test_coverage_and_source_identity(self):
        self.assertEqual(len(CASES), len(self.results))
        self.assertEqual(len({c["ticker"] for c in CASES}), 22)
        self.assertEqual(len({c["accession"] for c in CASES}), 23)
        self.assertEqual(
            Counter(c["category"] for c in CASES),
            {"per_share": 6, "treasury": 14, "statements": 80},
        )
        for c in CASES:
            with self.subTest(case=c["id"]):
                self.assertRegex(c["accession"], r"^\d{10}-\d{2}-\d{6}$")
                self.assertTrue(c["url"].startswith("https://www.sec.gov/Archives/edgar/data/"))
                self.assertIn("/" + c["accession"].replace("-", "") + "/", c["url"])
                self.assertTrue(c["section"])
                self.assertEqual(len(dict(c["inputs"])), len(c["inputs"]))
                periods = [date.fromisoformat(day) for day in c["periods"]]
                self.assertEqual(periods, sorted(set(periods)))
                self.assertLessEqual(periods[-1], datetime.fromisoformat(c["accepted_et"]).date())

    def test_round_trip_and_strict_inputs_on_every_question(self):
        parsed = parse_predictions(json.dumps(self.results))
        self.assertEqual(report(parsed), {"ok": True, "passed": 100, "total": 100, "errors": {}})
        for result in parsed.values():
            if result["status"] == "ok":
                key = next(iter(result["inputs"]))
                result["inputs"][key] += 1
            else:
                result["value"] = 0
        self.assertEqual(len(grade(parsed)), 100)

    def test_purr_balance_and_token_rollforward(self):
        purr = self.results["purr"]
        self.assertEqual(purr["value"], -3.14)
        self.assertEqual(purr["inputs"]["prior_shares"], 203_617_555 - 3_067_097)
        self.assertEqual(purr["inputs"]["current_shares"], 278_271_288 - 5_793_191)
        self.assertEqual(purr["inputs"]["current_shares"], self.results["purr_treasury"]["value"])
        self.assertEqual(self.results["purr_inflows"]["value"], 9_078_739 + 170_034)
        self.assertEqual(
            purr["inputs"]["current_numerator"], 29_275_085 + self.results["purr_inflows"]["value"]
        )

    def test_correct_number_with_wrong_evidence_fails(self):
        for count in (216_508_610, 277_008_716, 278_271_288):
            self.results["purr"]["inputs"]["current_shares"] = count
            self.assertEqual(grade(self.results), {"purr": ["inputs.current_shares"]})
        self.results["purr"]["inputs"] = [200_550_458, 272_478_097]
        self.assertEqual(grade(self.results), {"purr": ["inputs"]})

    def test_as_of_rules(self):
        for name, later in (("purr_20261104", "purr"), ("fwdi_20261216", "fwdi_total")):
            self.assertEqual(self.results[name], {"status": "unavailable"})
            self.results[name] = self.results[later]
            self.assertIn("status", grade(self.results)[name])
        self.assertEqual(self.results["fwdi_total"]["value"], 8_476_000)
        self.assertEqual(self.results["fwdi_pledged"]["value"], 4_044_000 + 775_000)
        self.assertEqual(self.results["fwdi_total"]["periods"], ["2026-12-11"])

    def test_strategy_share_bases_and_year_end(self):
        self.assertEqual(self.results["mstr"]["value"], 4.14)
        self.assertEqual(self.results["mstr_basic"]["value"], 1.85)
        self.assertEqual(
            self.results["mstr_basic"]["inputs"]["current_shares"], (238_540 + 19_640) * 1000
        )
        self.assertEqual(self.results["mstr_annual"]["value"], 22.77)
        self.assertEqual(self.results["mstr_dilution"]["value"], 32_835_000)
        self.assertEqual(self.results["mstr_added"]["value"], 225_030)
        self.results["mstr"] = self.results["mstr_basic"]
        self.assertEqual(
            grade(self.results),
            {"mstr": ["basis", "inputs.current_shares", "inputs.prior_shares", "value"]},
        )

    def test_apple_intermediate_rounding(self):
        inputs = self.results["aapl"]["inputs"]
        for side, eps in (("prior", 6.11), ("current", 6.13)):
            self.assertEqual(round(inputs[side + "_numerator"] / inputs[side + "_shares"], 2), eps)
        self.assertEqual(self.results["aapl"]["value"], 0.34)
        self.assertNotEqual(round((6.13 / 6.11 - 1) * 100, 2), 0.34)

    def test_valuation_and_receivables(self):
        self.assertEqual(self.results["bmnr_price"]["value"], 2466.84)
        self.assertEqual(self.results["bmnr_mark"]["value"], -27.02)
        self.assertEqual(self.results["bmnr_concentration"]["value"], 99.88)
        self.assertEqual(self.results["mara_total"]["value"], 44_893)
        self.assertEqual(
            self.results["mara_premium"]["value"],
            (3_223_989 + 968_436 - 2_415_963 - 401_334) * 1000,
        )
        self.assertEqual(self.results["mara_receivable"]["value"], 23.11)

    def test_signs_fiscal_calendars_and_share_units(self):
        self.assertEqual(self.results["coin_margin"]["inputs"]["prior_profit_usd"], -161_662_000)
        self.assertEqual(self.results["coin_margin"]["value"], 4034.94)
        self.assertEqual(self.results["hood_eps"]["value"], 2.17)
        self.assertEqual(self.results["hood_shares"]["inputs"]["current_shares"], 906_171_504)
        self.assertEqual(self.results["cost_shares"]["inputs"]["current_shares"], 444_803_000)
        self.assertEqual(self.results["goog_shares"]["inputs"]["current_shares"], 12_447_000_000)
        self.assertEqual(self.results["nvda_revenue"]["periods"], ["2024-01-28", "2025-01-26"])
        self.assertEqual(self.results["nvda_revenue"]["value"], 114.2)
        self.assertEqual(self.results["wmt_mix"]["inputs"]["revenue_usd"], 680_985_000_000)
        self.assertEqual(self.results["avgo_eps"]["value"], -2.07)

    def test_wrong_unit_accession_and_reversed_dates(self):
        self.results["purr"].update(
            accession=self.results["aapl"]["accession"],
            periods=self.results["purr"]["periods"][::-1],
            unit="bps",
        )
        self.assertEqual(grade(self.results), {"purr": ["accession", "periods", "unit"]})

    def test_no_ambiguous_success(self):
        self.assertEqual(len(grade({})), 100)
        result = report(dict(self.results, unknown={}))
        self.assertEqual(result["passed"], 100)
        self.assertFalse(result["ok"])
        self.assertIn("unknown", result["errors"])
        for raw in ('{"a": 1, "a": 2}', '{"a":{"x":1,"x":1}}', "NaN", "Infinity", "-Infinity"):
            with self.assertRaises(ValueError):
                parse_predictions(raw)
        for value in (True, "1", 1.001, None):
            self.results["amd_eps"]["inputs"]["current_eps"] = value
            self.assertEqual(grade(self.results), {"amd_eps": ["inputs.current_eps"]})
        with self.assertRaises(ValueError):
            grade({}, [])

    def test_exact_rounding(self):
        for sign in (1, -1):
            self.assertEqual(calculate("ratio", [("n", 201 * sign), ("d", 200)]), sign * 1.01)
        self.results["nvda_revenue"]["value"] = parse_predictions("114.200000000000001")
        self.assertEqual(grade(self.results), {"nvda_revenue": ["value"]})

    def test_questions_hide_reference_data(self):
        prompts = questions()["cases"]
        self.assertEqual(len(prompts), 100)
        for item in prompts:
            self.assertEqual(
                set(item),
                {
                    "id",
                    "ticker",
                    "company",
                    "form",
                    "category",
                    "question",
                    "as_of",
                    "url",
                    "index",
                    "input_keys",
                    "unit",
                },
            )
            self.assertTrue(item["index"].endswith("-index.htm"))
        self.assertEqual(len(select(ticker="mstr", category="per_share")), 3)
        with self.assertRaises(ValueError):
            select(ticker="invalid")

    def test_source_guide_covers_all_accessions(self):
        guide = (ROOT / "SOURCES.md").read_text(encoding="utf-8")
        for q in questions()["cases"]:
            self.assertIn(q["url"], guide)
            self.assertIn(q["index"], guide)

    def test_example_rejects_cover_date(self):
        def read(name):
            path = ROOT / "examples" / f"{name}.json"
            return parse_predictions(path.read_text(encoding="utf-8"))

        cases = select(case_id="purr")
        self.assertEqual(grade(read("balance-sheet"), cases), {})
        self.assertEqual(
            grade(read("cover-page"), cases), {"purr": ["inputs.current_shares", "value"]}
        )

    def test_chart_matches_filing_records(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        data = html.split('<script id="cases" type="application/json">', 1)[1].split(
            "</script>", 1
        )[0]
        self.assertEqual(json.loads(data), read_rows("per_share")[:4])


class CommandLine(unittest.TestCase):
    def run_cli(self, expected_code, *args, stdin=None):
        p = subprocess.run(
            [sys.executable, "-B", "-m", "sec_filing_checks", *args],
            cwd=ROOT,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(p.returncode, expected_code, p.stderr + p.stdout[:200])
        return json.loads(p.stdout) if expected_code != 2 else p.stderr

    def test_grade_and_filter(self):
        good = self.run_cli(0, "answers", "--id", "purr")
        self.assertEqual(
            self.run_cli(0, "grade", "-", "--id", "purr", stdin=json.dumps(good))["passed"], 1
        )
        self.assertEqual(self.run_cli(1, "grade", "-", stdin="{}")["passed"], 0)
        for bad in ("[]", "[", '{"purr":1,"purr":2}'):
            self.run_cli(2, "grade", "-", stdin=bad)
        self.run_cli(2, "questions", "--id", "unknown")

    def test_compare_identifies_regressions_even_at_equal_scores(self):
        with tempfile.TemporaryDirectory() as root:
            paths = [Path(root) / name for name in ("old.json", "new.json", "good.json")]
            for path, name in zip(paths, ["purr", "aapl", None], strict=True):
                data = answers()
                if name:
                    data[name]["value"] = 0
                path.write_text(json.dumps(data), encoding="utf-8-sig")
            result = self.run_cli(1, "compare", *paths[:2])
            self.assertEqual(result["regressed"], ["aapl"])
            self.assertEqual(result["fixed"], ["purr"])
            self.assertEqual(self.run_cli(0, "compare", *paths[1:])["fixed"], ["aapl"])


if __name__ == "__main__":
    unittest.main()
