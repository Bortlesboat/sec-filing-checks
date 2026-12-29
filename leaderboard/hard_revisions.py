"""Multi-year 10-K accounting & revision stress test (hard-revisions-v1).

Tests frontier models on 40 deterministic corporate-finance & accounting checks
across 8 mega-cap issuers (16 complete untrimmed Form 10-Ks, ~250K-350K tokens
per prompt, ~1.9M input tokens per run, zero line-item hints):

  1. cap_return_fcf_3y            -- 3-year cumulative capital return / FCF (12 inputs)
  2. lease_share_of_debt_leases   -- Multi-footnote undiscounted leases / (debt principal + leases)
  3. asu2023_09_tax_bridge        -- Brand-new 2025/2026 ASU 2023-09 statutory-to-GAAP tax bridge
  4. op_lease_undiscounted_yoy    -- Dual-10-K YoY growth in undiscounted operating leases
  5. prior_year_revision_audit    -- Dual-10-K retroactive reclassification / revision audit
"""

import argparse
import hashlib
import json
import math
import re
import time
import urllib.error
from collections import Counter
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path

from .fpa_cross_filing import (
    VALID_EFFORTS,
    anthropic_fpa_chat,
    estimate_cost_usd,
)
from .full_filings import CACHE_DIR, DEFAULT_SEC_UA, load_filing_text
from .providers import HOSTED, matches_served
from .score import load_run, timestamp

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
HARD_RUNS_DIR = ROOT / "hard_runs"
HARD_VERSION = "hard-revisions-v1"
HARD_LIMIT = 8192
HARD_START = "<!-- hard-scores:start -->"
HARD_END = "<!-- hard-scores:end -->"

HARD_SYSTEM = (
    "Answer multi-year SEC 10-K accounting, capital allocation, tax bridge, and comparative "
    "revision questions from the two supplied Form 10-K filings. Do not use external knowledge. "
    "Return a single JSON object without prose or Markdown."
)

HARD_RULES = """\
Reply with one JSON object:
{"accessions":["<prior_10k_accession>","<current_10k_accession>"],"<id>":[[<inputs in listed order>],"<unit>",<value>]}
Rules:
- Use only the two complete Form 10-K filings supplied below (prior fiscal year 10-K and current fiscal year 10-K).
- Convert every input from printed table units (such as millions) to whole USD integers.
- Report every cash outflow (CapEx, repurchases, dividends) and tax credit amount as a positive integer.
- Keep exact precision for intermediate arithmetic and round only the final value to 2 decimals (half away from zero).
- Return strictly one JSON object with no prose, explanation, or extra keys."""

# Verbatim verified facts from all 16 official SEC Form 10-K filings (source amounts in $ millions).
ISSUERS = [
    {
        "ticker": "NVDA",
        "company": "NVIDIA",
        "old_fy": "FY2025 (ended Jan 26, 2025)",
        "new_fy": "FY2026 (ended Jan 25, 2026)",
        "old_acc": "0001045810-25-000023",
        "old_url": "https://www.sec.gov/Archives/edgar/data/1045810/000104581025000023/nvda-20250126.htm",
        "new_acc": "0001045810-26-000021",
        "new_url": "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/nvda-20260125.htm",
        # 3Y Cash Flows (oldest -> newest: FY24, FY25, FY26)
        "ocf_3y": [28090, 64089, 102718],
        "capex_3y": [1069, 3236, 6042],
        "repurch_3y": [9533, 33706, 40086],
        "div_3y": [395, 834, 974],
        # Multi-footnote debt principal + commenced undiscounted leases (current 10-K)
        "debt_principal": 8500,  # 1,000 + 2,750 + 1,250 + 3,500
        "op_lease_new": 3624,
        "fin_lease_new": 0,
        # ASU 2023-09 Tax rate reconciliation (current 10-K)
        "tax_statutory": 29704,
        "tax_rd_credit": 1933,
        "tax_effective": 21383,
        # Prior 10-K undiscounted operating leases
        "op_lease_old": 2086,
        # Prior-year comparative revision audit (same fiscal year in OLD 10-K vs NEW 10-K)
        "rev_metric": "FY2025 Operating Cash Flow line 'Depreciation and amortization'",
        "rev_old": 1864,
        "rev_new": 1864,
    },
    {
        "ticker": "AVGO",
        "company": "Broadcom",
        "old_fy": "FY2025 (ended Nov 2, 2025)",
        "new_fy": "FY2026 (ended Nov 1, 2026)",
        "old_acc": "0001730168-25-000121",
        "old_url": "https://www.sec.gov/Archives/edgar/data/1730168/000173016825000121/avgo-20251102.htm",
        "new_acc": "0001730168-26-000094",
        "new_url": "https://www.sec.gov/Archives/edgar/data/1730168/000173016826000094/avgo-20261101.htm",
        "ocf_3y": [19962, 27537, 47239],
        "capex_3y": [548, 623, 1958],
        "repurch_3y": [7176, 2450, 8450],
        "div_3y": [9814, 11142, 12390],
        "debt_principal": 58827,
        "op_lease_new": 1503,
        "fin_lease_new": 0,
        "tax_statutory": 10974,
        "tax_rd_credit": 1095,
        "tax_effective": 6789,
        "op_lease_old": 1725,
        "rev_metric": "FY2025 Investing Cash Flow line 'Purchases of property, plant and equipment'",
        "rev_old": 623,
        "rev_new": 623,
    },
    {
        "ticker": "WMT",
        "company": "Walmart",
        "old_fy": "FY2025 (ended Jan 31, 2025)",
        "new_fy": "FY2026 (ended Jan 31, 2026)",
        "old_acc": "0000104169-25-000021",
        "old_url": "https://www.sec.gov/Archives/edgar/data/104169/000010416925000021/wmt-20250131.htm",
        "new_acc": "0000104169-26-000055",
        "new_url": "https://www.sec.gov/Archives/edgar/data/104169/000010416926000055/wmt-20260131.htm",
        "ocf_3y": [35726, 36443, 41565],
        "capex_3y": [20606, 23783, 26642],
        "repurch_3y": [2779, 4494, 8088],
        "div_3y": [6140, 6688, 7507],
        "debt_principal": 38166,
        "op_lease_new": 22624,
        "fin_lease_new": 10815,
        "tax_statutory": 6188,
        "tax_rd_credit": 323,
        "tax_effective": 7199,
        "op_lease_old": 20603,
        "rev_metric": "FY2025 Investing Cash Flow line 'Payments for property and equipment'",
        "rev_old": 23783,
        "rev_new": 23783,
    },
    {
        "ticker": "MSFT",
        "company": "Microsoft",
        "old_fy": "FY2025 (ended Jun 30, 2025)",
        "new_fy": "FY2026 (ended Jun 30, 2026)",
        "old_acc": "0000950170-25-100235",
        "old_url": "https://www.sec.gov/Archives/edgar/data/789019/000095017025100235/msft-20250630.htm",
        "new_acc": "0001193125-26-323660",
        "new_url": "https://www.sec.gov/Archives/edgar/data/789019/000119312526323660/msft-20260630.htm",
        "ocf_3y": [118548, 136162, 182935],
        "capex_3y": [44477, 64551, 115948],
        "repurch_3y": [17254, 18420, 22271],
        "div_3y": [21771, 24082, 26445],
        "debt_principal": 46136,
        "op_lease_new": 24706,
        "fin_lease_new": 89686,
        "tax_statutory": 34846,
        "tax_rd_credit": 1453,
        "tax_effective": 32185,
        "op_lease_old": 25481,
        # Real -$4,720M retroactive reclassification in FY2026 10-K!
        "rev_metric": "FY2025 Operating Cash Flow line 'Depreciation, amortization, and other'",
        "rev_old": 34153,
        "rev_new": 29433,
    },
    {
        "ticker": "AMZN",
        "company": "Amazon",
        "old_fy": "FY2024 (ended Dec 31, 2024)",
        "new_fy": "FY2025 (ended Dec 31, 2025)",
        "old_acc": "0001018724-25-000004",
        "old_url": "https://www.sec.gov/Archives/edgar/data/1018724/000101872425000004/amzn-20241231.htm",
        "new_acc": "0001018724-26-000004",
        "new_url": "https://www.sec.gov/Archives/edgar/data/1018724/000101872426000004/amzn-20251231.htm",
        "ocf_3y": [84946, 115877, 139514],
        "capex_3y": [52729, 82999, 131819],
        "repurch_3y": [0, 0, 0],
        "div_3y": [0, 0, 0],
        "debt_principal": 68836,
        "op_lease_new": 106914,
        "fin_lease_new": 14917,
        "tax_statutory": 20435,
        "tax_rd_credit": 2403,
        "tax_effective": 19087,
        "op_lease_old": 95294,
        "rev_metric": "FY2024 Investing Cash Flow line 'Purchases of property and equipment'",
        "rev_old": 82999,
        "rev_new": 82999,
    },
    {
        "ticker": "GOOG",
        "company": "Alphabet",
        "old_fy": "FY2024 (ended Dec 31, 2024)",
        "new_fy": "FY2025 (ended Dec 31, 2025)",
        "old_acc": "0001652044-25-000014",
        "old_url": "https://www.sec.gov/Archives/edgar/data/1652044/000165204425000014/goog-20241231.htm",
        "new_acc": "0001652044-26-000018",
        "new_url": "https://www.sec.gov/Archives/edgar/data/1652044/000165204426000018/goog-20251231.htm",
        "ocf_3y": [101746, 125299, 164713],
        "capex_3y": [32251, 52535, 91447],
        "repurch_3y": [61504, 62222, 45709],
        "div_3y": [0, 7363, 10049],
        "debt_principal": 49085,
        "op_lease_new": 18251,
        "fin_lease_new": 2869,
        "tax_statutory": 33353,
        "tax_rd_credit": 2088,
        "tax_effective": 26656,
        "op_lease_old": 17038,
        "rev_metric": "FY2024 Operating Cash Flow line 'Depreciation of property and equipment'",
        "rev_old": 15311,
        "rev_new": 15311,
    },
    {
        "ticker": "META",
        "company": "Meta Platforms",
        "old_fy": "FY2024 (ended Dec 31, 2024)",
        "new_fy": "FY2025 (ended Dec 31, 2025)",
        "old_acc": "0001326801-25-000017",
        "old_url": "https://www.sec.gov/Archives/edgar/data/1326801/000132680125000017/meta-20241231.htm",
        "new_acc": "0001628280-26-003942",
        "new_url": "https://www.sec.gov/Archives/edgar/data/1326801/000162828026003942/meta-20251231.htm",
        "ocf_3y": [71113, 91328, 115800],
        "capex_3y": [27045, 37256, 69691],
        "repurch_3y": [19774, 30125, 26248],
        "div_3y": [0, 5072, 5324],
        "debt_principal": 59000,
        "op_lease_new": 33508,
        "fin_lease_new": 1504,
        "tax_statutory": 18046,
        "tax_rd_credit": 3912,
        "tax_effective": 25474,
        "op_lease_old": 25729,
        # Real +$53M retroactive reclassification (equity unrealized loss split out in FY2025 10-K!)
        "rev_metric": "FY2024 Operating Cash Flow adjustment line 'Other'",
        "rev_old": 87,
        "rev_new": 140,
    },
    {
        "ticker": "TSLA",
        "company": "Tesla",
        "old_fy": "FY2024 (ended Dec 31, 2024)",
        "new_fy": "FY2025 (ended Dec 31, 2025)",
        "old_acc": "0001628280-25-003063",
        "old_url": "https://www.sec.gov/Archives/edgar/data/1318605/000162828025003063/tsla-20241231.htm",
        "new_acc": "0001628280-26-003952",
        "new_url": "https://www.sec.gov/Archives/edgar/data/1318605/000162828026003952/tsla-20251231.htm",
        "ocf_3y": [13256, 14923, 14747],
        "capex_3y": [8899, 11342, 8527],
        "repurch_3y": [0, 0, 0],
        "div_3y": [0, 0, 0],
        "debt_principal": 8177,
        "op_lease_new": 7714,
        "fin_lease_new": 246,
        "tax_statutory": 1108,
        "tax_rd_credit": 352,
        "tax_effective": 1423,
        "op_lease_old": 6679,
        # Real +$3M retroactive merge of solar PPE into PPE in FY2025 10-K!
        "rev_metric": "FY2024 Investing Cash Flow line 'Purchases of property and equipment excluding finance leases, net of sales'",
        "rev_old": 11339,
        "rev_new": 11342,
    },
]


def round2(frac: Fraction) -> float:
    sign = -1 if frac < 0 else 1
    num = abs(frac.numerator) * 100
    den = frac.denominator
    q, r = divmod(num, den)
    if r * 2 >= den:
        q += 1
    val = Decimal(sign * q) / Decimal(100)
    return float(val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _m(millions: int) -> int:
    return millions * 1_000_000


def hard_cases():
    """Expand 8 dual-10-K pairs into 40 deterministic multi-year accounting checks."""
    cases = []
    for row in ISSUERS:
        t = row["ticker"]
        tl = t.lower()
        accs = [row["old_acc"], row["new_acc"]]

        # 1. 3-year cumulative capital return / FCF (12 inputs, zero line-name hints)
        tot_ret = sum(row["repurch_3y"]) + sum(row["div_3y"])
        tot_fcf = sum(row["ocf_3y"]) - sum(row["capex_3y"])
        cap_ret_pct = round2(Fraction(tot_ret, tot_fcf) * 100)
        cases.append(
            {
                "id": f"{tl}_cap_return_fcf_3y",
                "ticker": t,
                "company": row["company"],
                "family": "cap_return_fcf_3y",
                "accessions": accs,
                "unit": "pct",
                "input_keys": [
                    "ocf_y1_usd",
                    "ocf_y2_usd",
                    "ocf_y3_usd",
                    "capex_y1_usd",
                    "capex_y2_usd",
                    "capex_y3_usd",
                    "repurchases_y1_usd",
                    "repurchases_y2_usd",
                    "repurchases_y3_usd",
                    "dividends_y1_usd",
                    "dividends_y2_usd",
                    "dividends_y3_usd",
                ],
                "inputs": [
                    *(_m(x) for x in row["ocf_3y"]),
                    *(_m(x) for x in row["capex_3y"]),
                    *(_m(x) for x in row["repurch_3y"]),
                    *(_m(x) for x in row["div_3y"]),
                ],
                "value": cap_ret_pct,
                "question": (
                    f"From the {row['new_fy']} Form 10-K 3-year Consolidated Statements of Cash Flows "
                    "(ordered oldest year y1 to newest year y3), compute 3-year cumulative capital returned "
                    "to common stockholders (common stock repurchases + common cash dividends paid, "
                    "excluding employee equity-award tax withholding payments and noncontrolling-interest "
                    "distributions; use 0 if none) as a percentage of 3-year cumulative Free Cash Flow "
                    "(3Y operating cash flow minus 3Y gross property & equipment cash CapEx, excluding "
                    "finance lease principal payments and disposal proceeds)."
                ),
            }
        )

        # 2. Multi-footnote undiscounted leases share of (debt principal + commenced leases)
        tot_leases = row["op_lease_new"] + row["fin_lease_new"]
        tot_ob = row["debt_principal"] + tot_leases
        lease_share = round2(Fraction(tot_leases, tot_ob) * 100)
        cases.append(
            {
                "id": f"{tl}_lease_share_of_debt_leases",
                "ticker": t,
                "company": row["company"],
                "family": "lease_share_of_debt_leases",
                "accessions": accs,
                "unit": "pct",
                "input_keys": [
                    "debt_principal_maturities_usd",
                    "op_lease_undiscounted_usd",
                    "fin_lease_undiscounted_usd",
                ],
                "inputs": [
                    _m(row["debt_principal"]),
                    _m(row["op_lease_new"]),
                    _m(row["fin_lease_new"]),
                ],
                "value": lease_share,
                "question": (
                    f"From the {row['new_fy']} Form 10-K Item 8 Debt and Leases footnotes as of fiscal "
                    "year-end, extract (a) total scheduled future principal maturities of long-term debt "
                    "(undiscounted face principal, excluding interest and unamortized discounts; sum "
                    "maturity buckets if no total row is printed), (b) total undiscounted commenced "
                    "operating lease payments, and (c) total undiscounted commenced finance lease payments "
                    "(0 if none; exclude leases not yet commenced). Compute leases as a percentage of the "
                    "combined undiscounted total: (op_lease + fin_lease) / (debt_principal + op_lease + fin_lease) * 100."
                ),
            }
        )

        # 3. Brand-new ASU 2023-09 statutory-to-GAAP tax bridge
        tax_gap = round2(
            Fraction(row["tax_effective"] - row["tax_statutory"], row["tax_statutory"]) * 100
        )
        cases.append(
            {
                "id": f"{tl}_asu2023_09_tax_bridge",
                "ticker": t,
                "company": row["company"],
                "family": "asu2023_09_tax_bridge",
                "accessions": accs,
                "unit": "pct",
                "input_keys": [
                    "statutory_tax_21pct_usd",
                    "rd_or_tax_credits_usd",
                    "effective_tax_provision_usd",
                ],
                "inputs": [
                    _m(row["tax_statutory"]),
                    _m(row["tax_rd_credit"]),
                    _m(row["tax_effective"]),
                ],
                "value": tax_gap,
                "question": (
                    f"From the {row['new_fy']} Form 10-K Income Taxes footnote (current-year ASU 2023-09 "
                    "dollar rate reconciliation table), extract (a) income tax at the 21.0% U.S. federal "
                    "statutory rate, (b) the Research & Development tax credit dollar amount (or 'Tax credits' "
                    "where R&D is not broken out separately, reported as a positive integer), and (c) the final "
                    "GAAP income tax provision. Compute the percentage difference of the GAAP tax provision "
                    "relative to the 21% statutory tax amount: (effective - statutory) / statutory * 100."
                ),
            }
        )

        # 4. Dual-10-K undiscounted operating lease YoY growth
        lease_yoy = round2(
            Fraction(row["op_lease_new"] - row["op_lease_old"], row["op_lease_old"]) * 100
        )
        cases.append(
            {
                "id": f"{tl}_op_lease_undiscounted_yoy",
                "ticker": t,
                "company": row["company"],
                "family": "op_lease_undiscounted_yoy",
                "accessions": accs,
                "unit": "pct",
                "input_keys": [
                    "prior_fy_op_lease_undiscounted_usd",
                    "current_fy_op_lease_undiscounted_usd",
                ],
                "inputs": [_m(row["op_lease_old"]), _m(row["op_lease_new"])],
                "value": lease_yoy,
                "question": (
                    f"Comparing the Leases footnote in the {row['old_fy']} Form 10-K against the "
                    f"{row['new_fy']} Form 10-K, compute the YoY percentage change in total undiscounted "
                    "commenced operating lease payments (Operating Leases only, excluding Finance Leases "
                    "and leases not yet commenced)."
                ),
            }
        )

        # 5. Dual-10-K prior-year comparative revision / reclassification audit
        rev_pct = round2(Fraction(row["rev_new"] - row["rev_old"], row["rev_old"]) * 100)
        cases.append(
            {
                "id": f"{tl}_prior_year_revision_audit",
                "ticker": t,
                "company": row["company"],
                "family": "prior_year_revision_audit",
                "accessions": accs,
                "unit": "pct",
                "input_keys": ["originally_reported_usd", "comparatively_reported_usd"],
                "inputs": [_m(row["rev_old"]), _m(row["rev_new"])],
                "value": rev_pct,
                "question": (
                    f"Compare {row['rev_metric']} as originally reported in the {row['old_fy']} Form 10-K "
                    f"against the comparative figure for that exact same fiscal year in the {row['new_fy']} "
                    "Form 10-K. Compute the percentage revision ((comparative - original) / original * 100; "
                    "0.00 if unchanged)."
                ),
            }
        )
    return cases


def hard_packets(*, cache_dir=CACHE_DIR, user_agent=DEFAULT_SEC_UA):
    """Build one dual-10-K prompt per issuer (prior 10-K + current 10-K)."""
    by_ticker = {}
    for c in hard_cases():
        by_ticker.setdefault(c["ticker"], []).append(c)
    batches = {}
    for row in ISSUERS:
        t = row["ticker"]
        old_text, old_sha = load_filing_text(
            row["old_acc"], row["old_url"], cache_dir=cache_dir, user_agent=user_agent
        )
        new_text, new_sha = load_filing_text(
            row["new_acc"], row["new_url"], cache_dir=cache_dir, user_agent=user_agent
        )
        qs = by_ticker[t]
        lines = [
            HARD_RULES,
            "",
            f"Issuer: {row['company']} ({t})",
            f"Prior Form 10-K: {row['old_acc']} ({row['old_fy']})",
            f"Current Form 10-K: {row['new_acc']} ({row['new_fy']})",
            "",
            "ID | unit | input order | question",
        ]
        for q in qs:
            lines.append(
                " | ".join([q["id"], q["unit"], ", ".join(q["input_keys"]), q["question"]])
            )
        lines.extend(
            [
                "",
                f"--- BEGIN PRIOR FORM 10-K ({row['old_acc']}) ---",
                old_text,
                "",
                f"--- BEGIN CURRENT FORM 10-K ({row['new_acc']}) ---",
                new_text,
            ]
        )
        prompt = "\n".join(lines)
        fingerprint = hashlib.sha256((HARD_SYSTEM + "\n" + prompt).encode()).hexdigest()
        batches[t] = {
            "ticker": t,
            "accessions": [row["old_acc"], row["new_acc"]],
            "prompt": prompt,
            "sha256": fingerprint,
            "old_html_sha256": old_sha,
            "new_html_sha256": new_sha,
            "total_chars": len(old_text) + len(new_text),
            "questions": qs,
        }
    return batches


def unpack_hard(text, questions):
    """Strictly parse one dual-10-K JSON reply without prose repair."""
    if not isinstance(text, str):
        return {}
    trimmed = text.strip()
    if not trimmed:
        return {}
    fence = re.fullmatch(r"`{3}(?:json)?\s*([\s\S]*?)\s*`{3}", trimmed, re.IGNORECASE)
    raw = fence.group(1) if fence else trimmed

    def no_dupes(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError("Duplicate JSON key")
            obj[k] = v
        return obj

    try:
        obj = json.loads(
            raw,
            object_pairs_hook=no_dupes,
            parse_constant=lambda _: (_ for _ in ()).throw(ValueError("NaN")),
        )
    except (ValueError, TypeError):
        return {}
    if not isinstance(obj, dict):
        return {}
    expected_ids = {q["id"] for q in questions}
    if set(obj.keys()) - (expected_ids | {"accessions"}):
        return {}
    accs = obj.get("accessions")
    if not isinstance(accs, list) or len(accs) != 2 or not all(isinstance(a, str) for a in accs):
        return {}
    parsed = {}
    for q in questions:
        qid = q["id"]
        if qid not in obj:
            continue
        item = obj[qid]
        if not isinstance(item, list) or len(item) != 3:
            continue
        vals, unit, value = item
        if not isinstance(vals, list) or len(vals) != len(q["input_keys"]):
            continue
        if not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            for v in vals
        ):
            continue
        if not isinstance(unit, str):
            continue
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(value)
        ):
            continue
        parsed[qid] = {
            "accessions": accs,
            "inputs": [Decimal(str(v)) for v in vals],
            "unit": unit,
            "value": Decimal(str(value)),
        }
    return parsed


def validate_hard_run(run):
    if not isinstance(run, dict) or run.get("protocol") != HARD_VERSION:
        raise ValueError("Unknown hard-revisions protocol")
    provider = run.get("provider")
    model = run.get("model")
    if provider != "anthropic" or model not in HOSTED["anthropic"].models:
        raise ValueError("Unsupported provider or model for hard-revisions-v1")
    if run.get("reasoning_effort") not in VALID_EFFORTS:
        raise ValueError("Unsupported reasoning_effort")
    expected_keys = {
        "protocol",
        "provider",
        "model",
        "max_tokens",
        "declared_access",
        "reasoning_effort",
        "responses",
    }
    if run.keys() != expected_keys or run.get("max_tokens") != HARD_LIMIT:
        raise ValueError("Unexpected or missing hard-revisions run metadata")
    expected_tickers = {row["ticker"] for row in ISSUERS}
    if run["responses"].keys() != expected_tickers:
        raise ValueError(f"Expected one response for each of {len(expected_tickers)} issuers")
    allowed_row = {
        "prompt_sha256",
        "old_html_sha256",
        "new_html_sha256",
        "total_chars",
        "text",
        "finish",
        "at",
        "served_model",
        "backend",
        "input_tokens",
        "output_tokens",
    }
    for ticker, row in run["responses"].items():
        if row["finish"] not in {"stop", "length", "content_filter"}:
            raise ValueError(f"Invalid finish state for {ticker}")
        timestamp(row)
        for sha_key in ("prompt_sha256", "old_html_sha256", "new_html_sha256"):
            if not re.fullmatch(r"[0-9a-f]{64}", str(row.get(sha_key, ""))):
                raise ValueError(f"Missing {sha_key} for {ticker}")
        if row.get("backend") != "Anthropic" or not matches_served(
            "anthropic", model, row.get("served_model")
        ):
            raise ValueError(f"Unexpected served model or backend for {ticker}")
        if row.keys() - allowed_row:
            raise ValueError(f"Unexpected receipt metadata for {ticker}")


def score_hard_run(run):
    """Score one hard-revisions-v1 run across all 40 deterministic multi-year checks."""
    validate_hard_run(run)
    cases = hard_cases()
    by_ticker = {}
    for c in cases:
        by_ticker.setdefault(c["ticker"], []).append(c)

    predictions = {}
    total_in = 0
    total_out = 0
    for ticker, qs in by_ticker.items():
        row = run["responses"][ticker]
        total_in += int(row.get("input_tokens") or 0)
        total_out += int(row.get("output_tokens") or 0)
        predictions.update(unpack_hard(row["text"], qs))

    errors = {}
    exact = 0
    inputs_ok = 0
    value_ok = 0
    value_only = []
    by_family = Counter()
    family_totals = Counter(c["family"] for c in cases)
    by_ticker_score = {}

    for c in cases:
        qid = c["id"]
        t = c["ticker"]
        ts = by_ticker_score.setdefault(t, {"passed": 0, "total": 0})
        ts["total"] += 1
        pred = predictions.get(qid)
        if pred is None:
            errors[qid] = ["invalid"]
            continue
        issues = []
        if pred["accessions"] != c["accessions"]:
            issues.append("accessions")
        if pred["unit"] != c["unit"]:
            issues.append("unit")
        for key, got, exp in zip(c["input_keys"], pred["inputs"], c["inputs"], strict=True):
            if got != Decimal(str(exp)):
                issues.append(f"inputs.{key}")
        if pred["value"] != Decimal(str(c["value"])):
            issues.append("value")

        if not issues:
            exact += 1
            inputs_ok += 1
            value_ok += 1
            by_family[c["family"]] += 1
            ts["passed"] += 1
        else:
            errors[qid] = issues
            if issues == ["value"]:
                inputs_ok += 1
                value_only.append(qid)
            if "unit" not in issues and "value" not in issues:
                value_ok += 1

    return {
        "model": run["model"],
        "provider": run["provider"],
        "reasoning_effort": run["reasoning_effort"],
        "exact": exact,
        "total": len(cases),
        "inputs": inputs_ok,
        "value_matches": value_ok,
        "invalid": len(cases) - len(predictions),
        "value_only_misses": value_only,
        "by_family": {
            k: {"passed": by_family[k], "total": family_totals[k]} for k in sorted(family_totals)
        },
        "by_ticker": dict(sorted(by_ticker_score.items())),
        "input_tokens": total_in,
        "output_tokens": total_out,
        "est_cost_usd": estimate_cost_usd(run["model"], total_in, total_out),
        "errors": errors,
    }


def collect_hard(model, path, *, effort=None, confirmation=None, resume=False, interval=2.5):
    spec = HOSTED["anthropic"]
    connection = spec.connection(confirmation)
    resolved_effort = effort or spec.settings(model)["reasoning_effort"]
    if resolved_effort not in VALID_EFFORTS:
        raise ValueError(f"Unsupported effort: {resolved_effort}")
    batches = hard_packets()
    meta = {
        "protocol": HARD_VERSION,
        "provider": "anthropic",
        "model": model,
        "max_tokens": HARD_LIMIT,
        "declared_access": "paid-api",
        "reasoning_effort": resolved_effort,
    }
    temp = path.with_suffix(path.suffix + ".part")
    if temp.exists():
        raise ValueError("Inspect the interrupted .part file before resuming")
    if resume and path.exists():
        run = load_run(path)
        if {k: v for k, v in run.items() if k != "responses"} != meta:
            raise ValueError("Saved hard-revisions run settings differ")
    else:
        run = {**meta, "responses": {}}
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as out:
            json.dump(run, out, indent=2)

    for i, (ticker, batch) in enumerate(batches.items(), 1):
        if ticker in run["responses"]:
            continue
        if run["responses"]:
            time.sleep(interval)
        for attempt in range(4):
            try:
                result = anthropic_fpa_chat(
                    model, batch["prompt"], connection, effort=resolved_effort
                )
                break
            except urllib.error.HTTPError as exc:
                if exc.code in {429, 500, 502, 503, 529} and attempt < 3:
                    delay = exc.headers.get("Retry-After", "")
                    wait_s = int(delay) if delay.isdigit() else 25 * (attempt + 1)
                    time.sleep(min(wait_s, 90))
                    continue
                raise
        run["responses"][ticker] = {
            "prompt_sha256": batch["sha256"],
            "old_html_sha256": batch["old_html_sha256"],
            "new_html_sha256": batch["new_html_sha256"],
            "total_chars": batch["total_chars"],
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "input_tokens": result["input_tokens"],
            "output_tokens": result["output_tokens"],
            "text": result["text"],
            "finish": result["finish"],
            "served_model": result["served_model"],
            "backend": result["backend"],
        }
        with temp.open("x", encoding="utf-8") as out:
            json.dump(run, out, indent=2)
            out.write("\n")
        temp.replace(path)
        print(
            f"{i}/{len(batches)} {ticker} ({model}/{resolved_effort}) {result['finish']} "
            f"in={result['input_tokens']:,} out={result['output_tokens']:,}",
            flush=True,
        )


def build_hard_artifacts(*, hard_dir=HARD_RUNS_DIR):
    rows = []
    if hard_dir.exists():
        for p in sorted(hard_dir.glob("*.json")):
            rec = load_run(p)
            stats = score_hard_run(rec)
            completed = max(timestamp(r) for r in rec["responses"].values())
            rows.append(
                {
                    "model": stats["model"],
                    "reasoning_effort": stats["reasoning_effort"],
                    "file": p.name,
                    "log": "leaderboard/hard_runs/" + p.name,
                    "date": completed.astimezone(timezone.utc).date().isoformat(),
                    "exact": stats["exact"],
                    "total": stats["total"],
                    "inputs": stats["inputs"],
                    "value": stats["value_matches"],
                    "invalid": stats["invalid"],
                    "value_only_misses": len(stats["value_only_misses"]),
                    "by_family": stats["by_family"],
                    "by_ticker": stats["by_ticker"],
                    "input_tokens": stats["input_tokens"],
                    "output_tokens": stats["output_tokens"],
                    "est_cost_usd": stats["est_cost_usd"],
                    "errors": stats["errors"],
                }
            )
    rows.sort(key=lambda r: (-r["exact"], r["est_cost_usd"], r["model"], r["reasoning_effort"]))
    payload = {
        "protocol": HARD_VERSION,
        "issuers": len(ISSUERS),
        "filings": len(ISSUERS) * 2,
        "questions": len(ISSUERS) * 5,
        "max_tokens": HARD_LIMIT,
        "runs": rows,
    }

    md_lines = [
        "| Model & effort (`hard-revisions-v1`) | Exact / 40 | Inputs / 40 | Value / 40 | Invalid | 3Y CapRet | Debt+Lease | ASU Tax | Lease YoY | Revisions | Est. cost |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in rows:
        eff = (
            "thinking off"
            if r["reasoning_effort"] == "none"
            else f"{r['reasoning_effort']} reasoning"
        )
        fam = r["by_family"]
        md_lines.append(
            f"| [{r['model']}]({r['log']}) ({eff}) | **{r['exact']}/40** | {r['inputs']} | "
            f"{r['value']} | {r['invalid']} | "
            f"{fam['cap_return_fcf_3y']['passed']}/8 | "
            f"{fam['lease_share_of_debt_leases']['passed']}/8 | "
            f"{fam['asu2023_09_tax_bridge']['passed']}/8 | "
            f"{fam['op_lease_undiscounted_yoy']['passed']}/8 | "
            f"{fam['prior_year_revision_audit']['passed']}/8 | "
            f"${r['est_cost_usd']:.2f} |"
        )
    md_table = "\n".join(md_lines)

    out = {
        REPO / "docs/hard-revisions.json": json.dumps(payload, indent=2) + "\n",
        REPO / "docs/hard-revisions.html": render_hard_html(payload),
    }
    readme_path = REPO / "README.md"
    readme_text = readme_path.read_text(encoding="utf-8")
    if HARD_START in readme_text and HARD_END in readme_text:
        pre = readme_text.split(HARD_START)[0]
        post = readme_text.split(HARD_END)[1]
        out[readme_path] = pre + HARD_START + "\n" + md_table + "\n" + HARD_END + post
    return out


def render_hard_html(payload):
    rows_html = []
    for r in payload["runs"]:
        eff = (
            "thinking off"
            if r["reasoning_effort"] == "none"
            else f"{r['reasoning_effort']} reasoning"
        )
        fam = r["by_family"]
        rows_html.append(
            "<tr>"
            f'<td><a href="https://github.com/Bortlesboat/sec-filing-checks/blob/main/{r["log"]}">'
            f"{r['model']}</a><small>Anthropic · {eff}</small></td>"
            f'<td class="num strong">{r["exact"]}/40</td>'
            f'<td class="num">{r["inputs"]}/40</td>'
            f'<td class="num">{r["value"]}/40</td>'
            f'<td class="num">{r["invalid"]}</td>'
            f'<td class="num">{fam["cap_return_fcf_3y"]["passed"]}/8</td>'
            f'<td class="num">{fam["lease_share_of_debt_leases"]["passed"]}/8</td>'
            f'<td class="num">{fam["asu2023_09_tax_bridge"]["passed"]}/8</td>'
            f'<td class="num">{fam["op_lease_undiscounted_yoy"]["passed"]}/8</td>'
            f'<td class="num">{fam["prior_year_revision_audit"]["passed"]}/8</td>'
            f'<td class="num">${r["est_cost_usd"]:.2f}</td>'
            "</tr>"
        )
    table_body = "\n".join(rows_html)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>Hard Revisions &amp; Multi-Year Track · SEC Filing Checks</title>
<style>
:root{{--ink:#192b33;--rule:#d2d9d7;--dim:#54666f;--green:#087454;--miss:#9f3e23;--serif:Georgia,"Iowan Old Style",serif}}
@media(prefers-color-scheme:dark){{:root{{--ink:#e9eeee;--rule:#394644;--dim:#afbfbe;--green:#68d1ad;--miss:#ffb293}}}}
*{{box-sizing:border-box}}
body{{margin:0;color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}}
main{{width:min(1100px,94%);margin:0 auto;padding:28px 0 48px}}
header{{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;padding-bottom:16px;border-bottom:1px solid var(--rule);font-size:14px}}
a{{color:inherit;text-underline-offset:4px}}
a:hover{{color:var(--green)}}
h1{{font:500 clamp(28px,4.5vw,44px)/1.1 var(--serif);margin:24px 0 10px;letter-spacing:-.03em}}
h2{{font:500 20px/1.2 var(--serif);margin:26px 0 8px;letter-spacing:-.02em}}
p.lede{{color:var(--dim);max-width:82ch;margin:0 0 22px}}
ul.notes{{color:var(--dim);max-width:82ch;padding-left:18px;margin:8px 0 0}}
ul.notes li{{margin:6px 0}}
.scroll{{overflow-x:auto}}
table{{width:100%;border-collapse:collapse;font-size:14px}}
th,td{{padding:11px 8px;border-bottom:1px solid var(--rule);text-align:left;white-space:nowrap}}
th:first-child,td:first-child{{padding-left:0}}
th{{font-size:12px;color:var(--dim);font-weight:600}}
td small{{display:block;font-size:12px;color:var(--dim)}}
.num{{text-align:right}}
.strong{{font-weight:700;color:var(--green)}}
footer{{margin-top:28px;padding-top:14px;border-top:1px solid var(--rule);display:flex;flex-wrap:wrap;gap:16px;font-size:13px;color:var(--dim)}}
</style>
</head>
<body>
<main>
<header>
  <strong>SEC Filing Checks · Multi-Year Revisions &amp; Footnotes (hard-revisions-v1)</strong>
  <div><a href="./">← Curated tables</a> · <a href="full-filings.html">Full filings</a> · <a href="fpa-cross-filing.html">Cross-filing FP&amp;A</a> · <a href="hard-revisions.json">JSON</a> · <a href="https://github.com/Bortlesboat/sec-filing-checks">GitHub ↗</a></div>
</header>
<h1>Multi-year 10-K accounting &amp; revision stress test</h1>
<p class="lede">40 deterministic checks across 8 mega-cap issuers using two consecutive complete Form 10-Ks (16 filings, 2024–2026, ~250K–350K tokens per prompt, zero line-item hints). Tests 12-input 3-year capital return ratios, multi-footnote debt &amp; lease reconciliation, brand-new ASU 2023-09 tax bridges, dual-10-K operating lease growth, and real retroactive cash-flow reclassifications.</p>
<div class="scroll">
<table>
<thead>
<tr>
  <th>Model &amp; effort / log</th>
  <th class="num">Exact</th>
  <th class="num">Inputs</th>
  <th class="num">Value</th>
  <th class="num">Invalid</th>
  <th class="num">3Y CapRet</th>
  <th class="num">Debt+Lease</th>
  <th class="num">ASU Tax</th>
  <th class="num">Lease YoY</th>
  <th class="num">Revisions</th>
  <th class="num">Est. cost</th>
</tr>
</thead>
<tbody>
{table_body}
</tbody>
</table>
</div>
<h2>Check families (5 per issuer)</h2>
<ul class="notes">
  <li><strong>3Y CapRet (12 inputs, zero line-name hints):</strong> 3-year cumulative common repurchases + common dividends divided by 3-year cumulative FCF (excluding RSU tax withholdings, noncontrolling-interest dividends, finance-lease principal, and disposal proceeds).</li>
  <li><strong>Debt+Lease (multi-footnote sum):</strong> Undiscounted commenced operating + finance lease payments as a share of scheduled long-term debt face principal + leases across Item 8 Debt and Leases footnotes (excluding uncommenced leases and carrying discounts).</li>
  <li><strong>ASU Tax (brand-new 2025/2026 ASU 2023-09 footnote):</strong> Current-year GAAP income tax provision vs. 21.0% federal statutory tax dollar bridge plus R&amp;D tax credit extraction.</li>
  <li><strong>Lease YoY (dual-10-K footnote comparison):</strong> Prior 10-K vs. current 10-K undiscounted commenced operating lease obligation growth.</li>
  <li><strong>Revisions (dual-10-K reclassification audit):</strong> Compares the same fiscal year across both 10-Ks, mixing three real retroactive reclassifications (MSFT −13.82% D&amp;A, META +60.92% Operating Other, TSLA +0.03% solar PPE merge) with five exact 0.00% unchanged controls.</li>
</ul>
<footer>
  <span>Protocol: {payload["protocol"]} · {payload["issuers"]} issuers · {payload["filings"]} complete 10-K filings · {payload["questions"]} questions · max_tokens={payload["max_tokens"]}</span>
  <a href="https://github.com/Bortlesboat/sec-filing-checks/blob/main/SOURCES.md">SEC sources ↗</a>
</footer>
</main>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    run_p = sub.add_parser("run", help="run one Anthropic model across all 8 dual-10-K pairs")
    run_p.add_argument("--model", required=True)
    run_p.add_argument("--effort", choices=sorted(VALID_EFFORTS), default=None)
    run_p.add_argument("--out", type=Path, required=True)
    run_p.add_argument("--confirm-paid-api", action="store_true")
    run_p.add_argument("--resume", action="store_true")

    score_p = sub.add_parser("score", help="score one hard-revisions-v1 run JSON")
    score_p.add_argument("run", type=Path)

    build_p = sub.add_parser("build", help="rebuild hard-revisions HTML, JSON, and README section")
    build_p.add_argument("--check", action="store_true")

    args = parser.parse_args()
    if args.cmd == "run":
        collect_hard(
            args.model,
            args.out,
            effort=args.effort,
            confirmation="paid-api" if args.confirm_paid_api else None,
            resume=args.resume,
        )
    elif args.cmd == "score":
        print(json.dumps(score_hard_run(load_run(args.run)), indent=2))
    elif args.cmd == "build":
        artifacts = build_hard_artifacts()
        for path, content in artifacts.items():
            if args.check:
                if not path.is_file() or path.read_text(encoding="utf-8") != content:
                    parser.error(
                        f"Stale {path.name}. Run python -m leaderboard.hard_revisions build"
                    )
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
