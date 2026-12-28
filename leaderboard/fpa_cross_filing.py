"""Cross-filing FP&A reconciliation benchmark (fpa-cross-filing-v1).

Tests frontier models on 50 deterministic corporate-finance reconciliations
across 10 mega-cap issuers (20 complete untrimmed SEC filings: 10 FY 10-Ks and
10 companion Q3 10-Qs, ~1.9M input tokens per run, no search, no calculator):

  1. q4_rev_growth        -- Cross-filing Q4 standalone YoY revenue growth (4 inputs)
  2. q4_op_margin_bps     -- Cross-filing Q4 standalone operating margin YoY bps (8 inputs)
  3. q4_capex_share       -- Cross-filing Q4 share of full-year cash CapEx (2 inputs)
  4. sbc_fcf_margin       -- Full-year SBC-adjusted Free Cash Flow margin (4 inputs)
  5. op_lease_interest_pct -- Deep-footnote ASC 842 operating lease imputed interest % (2 inputs)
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

from .full_filings import CACHE_DIR, DEFAULT_SEC_UA, load_filing_text
from .providers import ANTHROPIC_TEMPERATURE_MODELS, ANTHROPIC_VERSION, HOSTED, matches_served
from .run import ANTHROPIC_STOP, request
from .score import load_run, timestamp

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
FPA_RUNS_DIR = ROOT / "fpa_runs"
FPA_VERSION = "fpa-cross-filing-v1"
FPA_LIMIT = 8192
FPA_START = "<!-- fpa-scores:start -->"
FPA_END = "<!-- fpa-scores:end -->"
VALID_EFFORTS = frozenset({"none", "low", "medium", "high"})

FPA_SYSTEM = (
    "Answer SEC cross-filing FP&A reconciliation questions from the supplied filings. "
    "Do not use external knowledge. Return a single JSON object without prose or Markdown."
)

FPA_RULES = """\
Reply with one JSON object:
{"accessions":["<q3_10q_accession>","<fy_10k_accession>"],"<id>":[[<inputs in listed order>],"<unit>",<value>]}
Rules:
- Use only the two complete SEC filings provided below (Form 10-Q and Form 10-K).
- Convert every input from printed table units (such as millions) to whole USD integers.
- Report every CapEx outflow, stock-based compensation amount, and imputed interest amount as a positive integer.
- Keep exact precision for intermediate arithmetic and round only the final value to 2 decimals (half away from zero).
- Return strictly one JSON object with no prose, explanation, or extra keys."""

# Verbatim verified facts from the 20 official SEC EDGAR filings (all source amounts in $ millions).
ISSUERS = [
    {
        "ticker": "NVDA",
        "company": "NVIDIA",
        "fy_label": "FY2025 (ended Jan 26, 2025)",
        "q3_label": "9M FY2025 (ended Oct 27, 2024)",
        "q3_acc": "0001045810-24-000316",
        "q3_url": "https://www.sec.gov/Archives/edgar/data/1045810/000104581024000316/nvda-20241027.htm",
        "tenk_acc": "0001045810-25-000023",
        "tenk_url": "https://www.sec.gov/Archives/edgar/data/1045810/000104581025000023/nvda-20250126.htm",
        "capex_note": "Investing line 'Purchases related to property and equipment and intangible assets' (excluding financing principal payments)",
        "sbc_note": "Operating Cash Flows line 'Stock-based compensation expense'",
        "rev_note": "'Revenue'",
        "fy_prior_rev": 60922,
        "q3_prior_rev": 38819,
        "fy_curr_rev": 130497,
        "q3_curr_rev": 91166,
        "fy_prior_opinc": 32972,
        "q3_prior_opinc": 19358,
        "fy_curr_opinc": 81453,
        "q3_curr_opinc": 57419,
        "fy_capex": 3236,
        "q3_capex": 2159,
        "fy_ocf": 64089,
        "fy_sbc": 4737,
        "op_lease_interest": 279,
        "op_lease_total": 2086,
    },
    {
        "ticker": "MSFT",
        "company": "Microsoft",
        "fy_label": "FY2025 (ended Jun 30, 2025)",
        "q3_label": "9M FY2025 (ended Mar 31, 2025)",
        "q3_acc": "0000950170-25-061046",
        "q3_url": "https://www.sec.gov/Archives/edgar/data/789019/000095017025061046/msft-20250331.htm",
        "tenk_acc": "0000950170-25-100235",
        "tenk_url": "https://www.sec.gov/Archives/edgar/data/789019/000095017025100235/msft-20250630.htm",
        "capex_note": "Investing line 'Additions to property and equipment'",
        "sbc_note": "Operating Cash Flows line 'Stock-based compensation expense'",
        "rev_note": "'Total revenue'",
        "fy_prior_rev": 245122,
        "q3_prior_rev": 180395,
        "fy_curr_rev": 281724,
        "q3_curr_rev": 205283,
        "fy_prior_opinc": 109433,
        "q3_prior_opinc": 81508,
        "fy_curr_opinc": 128528,
        "q3_curr_opinc": 94205,
        "fy_capex": 64551,
        "q3_capex": 47472,
        "fy_ocf": 136162,
        "fy_sbc": 11974,
        "op_lease_interest": 2620,
        "op_lease_total": 25481,
    },
    {
        "ticker": "AMZN",
        "company": "Amazon",
        "fy_label": "FY2024 (ended Dec 31, 2024)",
        "q3_label": "9M FY2024 (ended Sep 30, 2024)",
        "q3_acc": "0001018724-24-000161",
        "q3_url": "https://www.sec.gov/Archives/edgar/data/1018724/000101872424000161/amzn-20240930.htm",
        "tenk_acc": "0001018724-25-000004",
        "tenk_url": "https://www.sec.gov/Archives/edgar/data/1018724/000101872425000004/amzn-20241231.htm",
        "capex_note": "gross Investing line 'Purchases of property and equipment' (excluding proceeds from sales and incentives)",
        "sbc_note": "Operating Cash Flows line 'Stock-based compensation'",
        "rev_note": "'Total net sales'",
        "fy_prior_rev": 574785,
        "q3_prior_rev": 404824,
        "fy_curr_rev": 637959,
        "q3_curr_rev": 450167,
        "fy_prior_opinc": 36852,
        "q3_prior_opinc": 23643,
        "fy_curr_opinc": 68593,
        "q3_curr_opinc": 47390,
        "fy_capex": 82999,
        "q3_capex": 55165,
        "fy_ocf": 115877,
        "fy_sbc": 22011,
        "op_lease_interest": 15698,
        "op_lease_total": 95294,
    },
    {
        "ticker": "GOOG",
        "company": "Alphabet",
        "fy_label": "FY2024 (ended Dec 31, 2024)",
        "q3_label": "9M FY2024 (ended Sep 30, 2024)",
        "q3_acc": "0001652044-24-000118",
        "q3_url": "https://www.sec.gov/Archives/edgar/data/1652044/000165204424000118/goog-20240930.htm",
        "tenk_acc": "0001652044-25-000014",
        "tenk_url": "https://www.sec.gov/Archives/edgar/data/1652044/000165204425000014/goog-20241231.htm",
        "capex_note": "Investing line 'Purchases of property and equipment'",
        "sbc_note": "Operating Cash Flows line 'Stock-based compensation expense'",
        "rev_note": "'Revenues'",
        "fy_prior_rev": 307394,
        "q3_prior_rev": 221084,
        "fy_curr_rev": 350018,
        "q3_curr_rev": 253549,
        "fy_prior_opinc": 84293,
        "q3_prior_opinc": 60596,
        "fy_curr_opinc": 112390,
        "q3_curr_opinc": 81418,
        "fy_capex": 52535,
        "q3_capex": 38259,
        "fy_ocf": 125299,
        "fy_sbc": 22785,
        "op_lease_interest": 2460,
        "op_lease_total": 17038,
    },
    {
        "ticker": "META",
        "company": "Meta Platforms",
        "fy_label": "FY2024 (ended Dec 31, 2024)",
        "q3_label": "9M FY2024 (ended Sep 30, 2024)",
        "q3_acc": "0001326801-24-000081",
        "q3_url": "https://www.sec.gov/Archives/edgar/data/1326801/000132680124000081/meta-20240930.htm",
        "tenk_acc": "0001326801-25-000017",
        "tenk_url": "https://www.sec.gov/Archives/edgar/data/1326801/000132680125000017/meta-20241231.htm",
        "capex_note": "Investing line 'Purchases of property and equipment' in the 10-K and 'Purchases of property and equipment, net' in the Q3 10-Q (excluding finance lease principal payments)",
        "sbc_note": "Operating Cash Flows line 'Share-based compensation'",
        "rev_note": "'Revenue'",
        "fy_prior_rev": 134902,
        "q3_prior_rev": 94791,
        "fy_curr_rev": 164501,
        "q3_curr_rev": 116116,
        "fy_prior_opinc": 46751,
        "q3_prior_opinc": 30367,
        "fy_curr_opinc": 69380,
        "q3_curr_opinc": 46016,
        "fy_capex": 37256,
        "q3_capex": 22831,
        "fy_ocf": 91328,
        "fy_sbc": 16690,
        "op_lease_interest": 5495,
        "op_lease_total": 25729,
    },
    {
        "ticker": "TSLA",
        "company": "Tesla",
        "fy_label": "FY2024 (ended Dec 31, 2024)",
        "q3_label": "9M FY2024 (ended Sep 30, 2024)",
        "q3_acc": "0001628280-24-043486",
        "q3_url": "https://www.sec.gov/Archives/edgar/data/1318605/000162828024043486/tsla-20240930.htm",
        "tenk_acc": "0001628280-25-003063",
        "tenk_url": "https://www.sec.gov/Archives/edgar/data/1318605/000162828025003063/tsla-20241231.htm",
        "capex_note": "Investing line 'Purchases of property and equipment excluding finance leases, net of sales' (excluding solar energy systems)",
        "sbc_note": "Operating Cash Flows line 'Stock-based compensation'",
        "rev_note": "'Total revenues'",
        "fy_prior_rev": 96773,
        "q3_prior_rev": 71606,
        "fy_curr_rev": 97690,
        "q3_curr_rev": 71983,
        "fy_prior_opinc": 8891,
        "q3_prior_opinc": 6827,
        "fy_curr_opinc": 7076,
        "q3_curr_opinc": 5493,
        "fy_capex": 11339,
        "q3_capex": 8556,
        "fy_ocf": 14923,
        "fy_sbc": 1999,
        "op_lease_interest": 1269,
        "op_lease_total": 6679,
    },
    {
        "ticker": "AMD",
        "company": "AMD",
        "fy_label": "FY2024 (ended Dec 28, 2024)",
        "q3_label": "9M FY2024 (ended Sep 28, 2024)",
        "q3_acc": "0000002488-24-000163",
        "q3_url": "https://www.sec.gov/Archives/edgar/data/2488/000000248824000163/amd-20240928.htm",
        "tenk_acc": "0000002488-25-000012",
        "tenk_url": "https://www.sec.gov/Archives/edgar/data/2488/000000248825000012/amd-20241228.htm",
        "capex_note": "Investing line 'Purchases of property and equipment'",
        "sbc_note": "Operating Cash Flows line 'Stock-based compensation'",
        "rev_note": "'Net revenue'",
        "fy_prior_rev": 22680,
        "q3_prior_rev": 16512,
        "fy_curr_rev": 25785,
        "q3_curr_rev": 18127,
        "fy_prior_opinc": 401,
        "q3_prior_opinc": 59,
        "fy_curr_opinc": 1900,
        "q3_curr_opinc": 1029,
        "fy_capex": 636,
        "q3_capex": 428,
        "fy_ocf": 3041,
        "fy_sbc": 1407,
        "op_lease_interest": 124,
        "op_lease_total": 724,
    },
    {
        "ticker": "CRM",
        "company": "Salesforce",
        "fy_label": "FY2025 (ended Jan 31, 2025)",
        "q3_label": "9M FY2025 (ended Oct 31, 2024)",
        "q3_acc": "0001108524-24-000034",
        "q3_url": "https://www.sec.gov/Archives/edgar/data/1108524/000110852424000034/crm-20241031.htm",
        "tenk_acc": "0001108524-25-000006",
        "tenk_url": "https://www.sec.gov/Archives/edgar/data/1108524/000110852425000006/crm-20250131.htm",
        "capex_note": "Investing line 'Capital expenditures'",
        "sbc_note": "Operating Cash Flows line 'Stock-based compensation expense'",
        "rev_note": "'Total revenues'",
        "fy_prior_rev": 34857,
        "q3_prior_rev": 25570,
        "fy_curr_rev": 37895,
        "q3_curr_rev": 27902,
        "fy_prior_opinc": 5011,
        "q3_prior_opinc": 3389,
        "fy_curr_opinc": 7205,
        "q3_curr_opinc": 5385,
        "fy_capex": 658,
        "q3_capex": 504,
        "fy_ocf": 13092,
        "fy_sbc": 3183,
        "op_lease_interest": 337,
        "op_lease_total": 3296,
    },
    {
        "ticker": "ADBE",
        "company": "Adobe",
        "fy_label": "FY2024 (ended Nov 29, 2024)",
        "q3_label": "9M FY2024 (ended Aug 30, 2024)",
        "q3_acc": "0000796343-24-000208",
        "q3_url": "https://www.sec.gov/Archives/edgar/data/796343/000079634324000208/adbe-20240830.htm",
        "tenk_acc": "0000796343-25-000004",
        "tenk_url": "https://www.sec.gov/Archives/edgar/data/796343/000079634325000004/adbe-20241129.htm",
        "capex_note": "Investing line 'Purchases of property and equipment'",
        "sbc_note": "Operating Cash Flows line 'Stock-based compensation'",
        "rev_note": "'Total revenue'",
        "fy_prior_rev": 19409,
        "q3_prior_rev": 14361,
        "fy_curr_rev": 21505,
        "q3_curr_rev": 15899,
        "fy_prior_opinc": 6650,
        "q3_prior_opinc": 4907,
        "fy_curr_opinc": 6741,
        "q3_curr_opinc": 4784,
        "fy_capex": 183,
        "q3_capex": 135,
        "fy_ocf": 8056,
        "fy_sbc": 1833,
        "op_lease_interest": 35,
        "op_lease_total": 463,
    },
    {
        "ticker": "WMT",
        "company": "Walmart",
        "fy_label": "FY2025 (ended Jan 31, 2025)",
        "q3_label": "9M FY2025 (ended Oct 31, 2024)",
        "q3_acc": "0000104169-24-000178",
        "q3_url": "https://www.sec.gov/Archives/edgar/data/104169/000010416924000178/wmt-20241031.htm",
        "tenk_acc": "0000104169-25-000021",
        "tenk_url": "https://www.sec.gov/Archives/edgar/data/104169/000010416925000021/wmt-20250131.htm",
        "capex_note": "Investing line 'Payments for property and equipment' (excluding proceeds from disposals)",
        "sbc_note": "Note 3 (Shareholders' Equity) 'Share-based compensation expense'",
        "rev_note": "'Total revenues' (including Membership and other income, not Net sales alone)",
        "fy_prior_rev": 648125,
        "q3_prior_rev": 474737,
        "fy_curr_rev": 680985,
        "q3_curr_rev": 500431,
        "fy_prior_opinc": 27012,
        "q3_prior_opinc": 19758,
        "fy_curr_opinc": 29348,
        "q3_curr_opinc": 21489,
        "fy_capex": 23783,
        "q3_capex": 16696,
        "fy_ocf": 36443,
        "fy_sbc": 2769,
        "op_lease_interest": 6279,
        "op_lease_total": 20603,
    },
]

# Reference pricing ($ / million input and output tokens, Anthropic standard tier Dec 2026)
ANTHROPIC_PRICING = {
    "claude-opus-5-6": (4.0, 20.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-6": (2.0, 10.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}


def round2(frac: Fraction) -> float:
    """Round an exact Fraction to 2 decimal places, half away from zero."""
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


def fpa_cases():
    """Expand the 10 issuer pairs into 50 deterministic FP&A reconciliation cases."""
    cases = []
    for row in ISSUERS:
        t = row["ticker"]
        tl = t.lower()
        accs = [row["q3_acc"], row["tenk_acc"]]

        # 1. Cross-filing Q4 standalone YoY revenue growth
        q4_prior_rev = row["fy_prior_rev"] - row["q3_prior_rev"]
        q4_curr_rev = row["fy_curr_rev"] - row["q3_curr_rev"]
        rev_growth = round2(Fraction(q4_curr_rev - q4_prior_rev, q4_prior_rev) * 100)
        cases.append(
            {
                "id": f"{tl}_q4_rev_growth",
                "ticker": t,
                "company": row["company"],
                "family": "q4_rev_growth",
                "accessions": accs,
                "unit": "pct",
                "input_keys": [
                    "fy_prior_revenue_usd",
                    "ytd9m_prior_revenue_usd",
                    "fy_current_revenue_usd",
                    "ytd9m_current_revenue_usd",
                ],
                "inputs": [
                    _m(row["fy_prior_rev"]),
                    _m(row["q3_prior_rev"]),
                    _m(row["fy_curr_rev"]),
                    _m(row["q3_curr_rev"]),
                ],
                "value": rev_growth,
                "question": (
                    f"Using {row['rev_note']} from both the {row['fy_label']} Form 10-K and "
                    f"{row['q3_label']} Form 10-Q, back out standalone Q4 revenue (FY minus 9M) "
                    f"for both the current and prior fiscal years and compute Q4 YoY revenue growth (%)."
                ),
            }
        )

        # 2. Cross-filing Q4 standalone operating margin YoY change (bps)
        q4_prior_op = row["fy_prior_opinc"] - row["q3_prior_opinc"]
        q4_curr_op = row["fy_curr_opinc"] - row["q3_curr_opinc"]
        mgn_bps = round2(
            (Fraction(q4_curr_op, q4_curr_rev) - Fraction(q4_prior_op, q4_prior_rev)) * 10000
        )
        cases.append(
            {
                "id": f"{tl}_q4_op_margin_bps",
                "ticker": t,
                "company": row["company"],
                "family": "q4_op_margin_bps",
                "accessions": accs,
                "unit": "bps",
                "input_keys": [
                    "fy_prior_opinc_usd",
                    "ytd9m_prior_opinc_usd",
                    "fy_prior_revenue_usd",
                    "ytd9m_prior_revenue_usd",
                    "fy_current_opinc_usd",
                    "ytd9m_current_opinc_usd",
                    "fy_current_revenue_usd",
                    "ytd9m_current_revenue_usd",
                ],
                "inputs": [
                    _m(row["fy_prior_opinc"]),
                    _m(row["q3_prior_opinc"]),
                    _m(row["fy_prior_rev"]),
                    _m(row["q3_prior_rev"]),
                    _m(row["fy_curr_opinc"]),
                    _m(row["q3_curr_opinc"]),
                    _m(row["fy_curr_rev"]),
                    _m(row["q3_curr_rev"]),
                ],
                "value": mgn_bps,
                "question": (
                    f"Using GAAP Operating Income and {row['rev_note']} from the {row['fy_label']} "
                    f"10-K and {row['q3_label']} 10-Q, back out standalone Q4 operating margin "
                    f"(Q4 OpInc / Q4 Revenue) for both years and compute the YoY change in basis points (bps)."
                ),
            }
        )

        # 3. Cross-filing Q4 share of full-year Cash CapEx (%)
        q4_capex = row["fy_capex"] - row["q3_capex"]
        capex_share = round2(Fraction(q4_capex, row["fy_capex"]) * 100)
        cases.append(
            {
                "id": f"{tl}_q4_capex_share",
                "ticker": t,
                "company": row["company"],
                "family": "q4_capex_share",
                "accessions": accs,
                "unit": "pct",
                "input_keys": ["fy_capex_usd", "ytd9m_capex_usd"],
                "inputs": [_m(row["fy_capex"]), _m(row["q3_capex"])],
                "value": capex_share,
                "question": (
                    f"Using {row['capex_note']} from the {row['fy_label']} 10-K and "
                    f"{row['q3_label']} 10-Q Cash Flow statements, what percentage of full-year "
                    f"CapEx occurred in standalone Q4 ((FY - 9M) / FY * 100)?"
                ),
            }
        )

        # 4. Full-year SBC-adjusted Free Cash Flow Margin (%)
        sbc_fcf = row["fy_ocf"] - row["fy_capex"] - row["fy_sbc"]
        sbc_fcf_margin = round2(Fraction(sbc_fcf, row["fy_curr_rev"]) * 100)
        cases.append(
            {
                "id": f"{tl}_sbc_fcf_margin",
                "ticker": t,
                "company": row["company"],
                "family": "sbc_fcf_margin",
                "accessions": accs,
                "unit": "pct",
                "input_keys": [
                    "fy_ocf_usd",
                    "fy_capex_usd",
                    "fy_sbc_usd",
                    "fy_revenue_usd",
                ],
                "inputs": [
                    _m(row["fy_ocf"]),
                    _m(row["fy_capex"]),
                    _m(row["fy_sbc"]),
                    _m(row["fy_curr_rev"]),
                ],
                "value": sbc_fcf_margin,
                "question": (
                    f"For {row['fy_label']} from the Form 10-K, compute SBC-adjusted Free Cash Flow "
                    f"margin: (Net cash provided by operating activities - CapEx [{row['capex_note']}] "
                    f"- SBC [{row['sbc_note']}]) / {row['rev_note']} * 100."
                ),
            }
        )

        # 5. Deep-footnote ASC 842 Operating Lease Imputed Interest (%)
        lease_pct = round2(Fraction(row["op_lease_interest"], row["op_lease_total"]) * 100)
        cases.append(
            {
                "id": f"{tl}_op_lease_interest_pct",
                "ticker": t,
                "company": row["company"],
                "family": "op_lease_interest_pct",
                "accessions": accs,
                "unit": "pct",
                "input_keys": [
                    "op_lease_imputed_interest_usd",
                    "op_lease_undiscounted_total_usd",
                ],
                "inputs": [_m(row["op_lease_interest"]), _m(row["op_lease_total"])],
                "value": lease_pct,
                "question": (
                    f"From the Leases footnote in the {row['fy_label']} Form 10-K as of fiscal "
                    f"year-end, for Operating Leases only (excluding Finance Leases), what percentage "
                    f"of total undiscounted lease payments represents imputed interest "
                    f"(imputed_interest / total_undiscounted_operating_lease_payments * 100)?"
                ),
            }
        )
    return cases


def fpa_packets(*, cache_dir=CACHE_DIR, user_agent=DEFAULT_SEC_UA):
    """Build one dual-filing prompt per issuer (Q3 10-Q + FY 10-K)."""
    by_ticker = {}
    for c in fpa_cases():
        by_ticker.setdefault(c["ticker"], []).append(c)

    batches = {}
    for row in ISSUERS:
        t = row["ticker"]
        q3_text, q3_sha = load_filing_text(
            row["q3_acc"], row["q3_url"], cache_dir=cache_dir, user_agent=user_agent
        )
        k_text, k_sha = load_filing_text(
            row["tenk_acc"], row["tenk_url"], cache_dir=cache_dir, user_agent=user_agent
        )
        qs = by_ticker[t]
        lines = [
            FPA_RULES,
            "",
            f"Issuer: {row['company']} ({t})",
            f"Q3 Form 10-Q: {row['q3_acc']} ({row['q3_label']})",
            f"FY Form 10-K: {row['tenk_acc']} ({row['fy_label']})",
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
                f"--- BEGIN Q3 FORM 10-Q ({row['q3_acc']}) ---",
                q3_text,
                "",
                f"--- BEGIN FY FORM 10-K ({row['tenk_acc']}) ---",
                k_text,
            ]
        )
        prompt = "\n".join(lines)
        fingerprint = hashlib.sha256((FPA_SYSTEM + "\n" + prompt).encode()).hexdigest()
        batches[t] = {
            "ticker": t,
            "accessions": [row["q3_acc"], row["tenk_acc"]],
            "prompt": prompt,
            "sha256": fingerprint,
            "q3_html_sha256": q3_sha,
            "tenk_html_sha256": k_sha,
            "total_chars": len(q3_text) + len(k_text),
            "questions": qs,
        }
    return batches


def unpack_fpa(text, questions):
    """Strictly parse one dual-filing JSON reply with zero prose repair."""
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


def anthropic_fpa_chat(model, prompt, connection, *, effort):
    """Send one dual-filing Messages API request to Anthropic and strip thinking blocks."""
    endpoint, key = connection
    body = {
        "model": model,
        "system": FPA_SYSTEM,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": FPA_LIMIT,
    }
    if model in ANTHROPIC_TEMPERATURE_MODELS:
        body["temperature"] = 0.2
    if effort == "none":
        body["thinking"] = {"type": "disabled"}
    else:
        body["thinking"] = {"type": "adaptive"}
        body["output_config"] = {"effort": effort}
    headers = {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}
    reply = request(endpoint, body, None, headers)
    if reply.get("error") or not matches_served("anthropic", model, reply.get("model")):
        raise ValueError("Missing completion or unexpected served model")
    blocks = reply.get("content")
    if not isinstance(blocks, list):
        raise TypeError("Expected content blocks in Anthropic response")
    parts = []
    for block in blocks:
        if not isinstance(block, dict):
            raise TypeError("Unexpected content block in Anthropic response")
        kind = block.get("type")
        if kind in {"thinking", "redacted_thinking"}:
            if effort == "none":
                raise ValueError("Expected final answer text without private reasoning")
            continue
        if kind == "text":
            if not isinstance(block.get("text"), str):
                raise TypeError("Expected text string in Anthropic response")
            parts.append(block["text"])
    text = "".join(parts)
    if re.search(r"</?think(?:ing)?>", text, re.IGNORECASE):
        raise ValueError("Expected final answer text without private reasoning")
    finish = ANTHROPIC_STOP.get(reply.get("stop_reason"))
    if not finish:
        raise ValueError("Unexpected Anthropic stop_reason")
    usage = reply.get("usage") or {}
    return {
        "text": text,
        "finish": finish,
        "served_model": reply["model"],
        "backend": HOSTED["anthropic"].name,
        "input_tokens": int(usage.get("input_tokens") or 0),
        "output_tokens": int(usage.get("output_tokens") or 0),
    }


def validate_fpa_run(run):
    """Validate structure, metadata, and completeness of one fpa-cross-filing-v1 log."""
    if not isinstance(run, dict) or run.get("protocol") != FPA_VERSION:
        raise ValueError("Unknown cross-filing protocol")
    provider = run.get("provider")
    model = run.get("model")
    if provider != "anthropic" or model not in HOSTED["anthropic"].models:
        raise ValueError("Unsupported provider or model for fpa-cross-filing-v1")
    effort = run.get("reasoning_effort")
    if effort not in VALID_EFFORTS:
        raise ValueError(f"Unsupported reasoning_effort: {effort}")
    expected_keys = {
        "protocol",
        "provider",
        "model",
        "max_tokens",
        "declared_access",
        "reasoning_effort",
        "responses",
    }
    if run.keys() != expected_keys or run.get("max_tokens") != FPA_LIMIT:
        raise ValueError("Unexpected or missing cross-filing run metadata")
    if run.get("declared_access") != "paid-api":
        raise ValueError("Expected declared_access='paid-api'")
    expected_tickers = {row["ticker"] for row in ISSUERS}
    if run["responses"].keys() != expected_tickers:
        raise ValueError(f"Expected one response for each of {len(expected_tickers)} issuers")
    allowed_row = {
        "prompt_sha256",
        "q3_html_sha256",
        "tenk_html_sha256",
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
        for sha_key in ("prompt_sha256", "q3_html_sha256", "tenk_html_sha256"):
            if not re.fullmatch(r"[0-9a-f]{64}", str(row.get(sha_key, ""))):
                raise ValueError(f"Missing {sha_key} for {ticker}")
        if row.get("backend") != "Anthropic" or not matches_served(
            "anthropic", model, row.get("served_model")
        ):
            raise ValueError(f"Unexpected served model or backend for {ticker}")
        if row.keys() - allowed_row:
            raise ValueError(f"Unexpected receipt metadata for {ticker}")


def estimate_cost_usd(model, input_tokens, output_tokens):
    in_rate, out_rate = ANTHROPIC_PRICING.get(model, (0.0, 0.0))
    return round((input_tokens * in_rate + output_tokens * out_rate) / 1_000_000, 2)


def score_fpa_run(run):
    """Score one fpa-cross-filing-v1 run across all 50 deterministic FP&A checks."""
    validate_fpa_run(run)
    cases = fpa_cases()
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
        predictions.update(unpack_fpa(row["text"], qs))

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


def collect_fpa(model, path, *, effort=None, confirmation=None, resume=False, interval=2.5):
    """Run one Anthropic model + effort setting across all 10 dual-filing pairs."""
    spec = HOSTED["anthropic"]
    connection = spec.connection(confirmation)
    resolved_effort = effort or spec.settings(model)["reasoning_effort"]
    if resolved_effort not in VALID_EFFORTS:
        raise ValueError(f"Unsupported effort: {resolved_effort}")
    batches = fpa_packets()
    meta = {
        "protocol": FPA_VERSION,
        "provider": "anthropic",
        "model": model,
        "max_tokens": FPA_LIMIT,
        "declared_access": "paid-api",
        "reasoning_effort": resolved_effort,
    }
    temp = path.with_suffix(path.suffix + ".part")
    if temp.exists():
        raise ValueError("Inspect the interrupted .part file before resuming")
    if resume and path.exists():
        run = load_run(path)
        if {k: v for k, v in run.items() if k != "responses"} != meta:
            raise ValueError("Saved cross-filing run settings differ")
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
                    wait_s = int(delay) if delay.isdigit() else 20 * (attempt + 1)
                    time.sleep(min(wait_s, 90))
                    continue
                raise
        run["responses"][ticker] = {
            "prompt_sha256": batch["sha256"],
            "q3_html_sha256": batch["q3_html_sha256"],
            "tenk_html_sha256": batch["tenk_html_sha256"],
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


def build_fpa_artifacts(*, fpa_dir=FPA_RUNS_DIR):
    """Build docs/fpa-cross-filing.json, docs/fpa-cross-filing.html, and README section."""
    rows = []
    if fpa_dir.exists():
        for p in sorted(fpa_dir.glob("*.json")):
            rec = load_run(p)
            stats = score_fpa_run(rec)
            completed = max(timestamp(r) for r in rec["responses"].values())
            rows.append(
                {
                    "model": stats["model"],
                    "reasoning_effort": stats["reasoning_effort"],
                    "file": p.name,
                    "log": "leaderboard/fpa_runs/" + p.name,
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
        "protocol": FPA_VERSION,
        "issuers": len(ISSUERS),
        "filings": len(ISSUERS) * 2,
        "questions": len(ISSUERS) * 5,
        "max_tokens": FPA_LIMIT,
        "runs": rows,
    }

    md_lines = [
        "| Model & effort (`fpa-cross-filing-v1`) | Exact / 50 | Inputs / 50 | Value / 50 | Invalid | Q4 Rev | Q4 Margin | Q4 CapEx | SBC FCF | Leases | Est. cost |",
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
            f"| [{r['model']}]({r['log']}) ({eff}) | **{r['exact']}/50** | {r['inputs']} | "
            f"{r['value']} | {r['invalid']} | "
            f"{fam['q4_rev_growth']['passed']}/10 | "
            f"{fam['q4_op_margin_bps']['passed']}/10 | "
            f"{fam['q4_capex_share']['passed']}/10 | "
            f"{fam['sbc_fcf_margin']['passed']}/10 | "
            f"{fam['op_lease_interest_pct']['passed']}/10 | "
            f"${r['est_cost_usd']:.2f} |"
        )
    md_table = "\n".join(md_lines)

    out = {
        REPO / "docs/fpa-cross-filing.json": json.dumps(payload, indent=2) + "\n",
        REPO / "docs/fpa-cross-filing.html": render_fpa_html(payload),
    }
    readme_path = REPO / "README.md"
    readme_text = readme_path.read_text(encoding="utf-8")
    if FPA_START in readme_text and FPA_END in readme_text:
        pre = readme_text.split(FPA_START)[0]
        post = readme_text.split(FPA_END)[1]
        out[readme_path] = pre + FPA_START + "\n" + md_table + "\n" + FPA_END + post
    return out


def render_fpa_html(payload):
    """Render static HTML page for the cross-filing FP&A benchmark track."""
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
            f'<td class="num strong">{r["exact"]}/50</td>'
            f'<td class="num">{r["inputs"]}/50</td>'
            f'<td class="num">{r["value"]}/50</td>'
            f'<td class="num">{r["invalid"]}</td>'
            f'<td class="num">{fam["q4_rev_growth"]["passed"]}/10</td>'
            f'<td class="num">{fam["q4_op_margin_bps"]["passed"]}/10</td>'
            f'<td class="num">{fam["q4_capex_share"]["passed"]}/10</td>'
            f'<td class="num">{fam["sbc_fcf_margin"]["passed"]}/10</td>'
            f'<td class="num">{fam["op_lease_interest_pct"]["passed"]}/10</td>'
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
<title>Cross-Filing FP&amp;A Track · SEC Filing Checks</title>
<style>
:root{{--ink:#192b33;--rule:#d2d9d7;--dim:#54666f;--green:#087454;--miss:#9f3e23;--serif:Georgia,"Iowan Old Style",serif}}
@media(prefers-color-scheme:dark){{:root{{--ink:#e9eeee;--rule:#394644;--dim:#afbfbe;--green:#68d1ad;--miss:#ffb293}}}}
*{{box-sizing:border-box}}
body{{margin:0;color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}}
main{{width:min(1080px,94%);margin:0 auto;padding:28px 0 48px}}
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
th,td{{padding:11px 9px;border-bottom:1px solid var(--rule);text-align:left;white-space:nowrap}}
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
  <strong>SEC Filing Checks · Cross-Filing FP&amp;A (fpa-cross-filing-v1)</strong>
  <div><a href="./">← Curated tables</a> · <a href="full-filings.html">Full filings</a> · <a href="fpa-cross-filing.json">JSON</a> · <a href="https://github.com/Bortlesboat/sec-filing-checks">GitHub ↗</a></div>
</header>
<h1>Cross-filing FP&amp;A reconciliations</h1>
<p class="lede">50 deterministic corporate-finance reconciliations across 10 mega-cap issuers (NVDA, MSFT, AMZN, GOOG, META, TSLA, AMD, CRM, ADBE, WMT). Each prompt supplies two complete untrimmed SEC filings—the companion Q3 Form 10-Q and full-year Form 10-K (~150K–280K tokens per request, ~1.9M input tokens per run, no search, no calculator).</p>
<div class="scroll">
<table>
<thead>
<tr>
  <th>Model &amp; effort / log</th>
  <th class="num">Exact</th>
  <th class="num">Inputs</th>
  <th class="num">Value</th>
  <th class="num">Invalid</th>
  <th class="num">Q4 Rev</th>
  <th class="num">Q4 Margin</th>
  <th class="num">Q4 CapEx</th>
  <th class="num">SBC FCF</th>
  <th class="num">Leases</th>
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
  <li><strong>Q4 Rev (4 inputs across 2 filings):</strong> Back out standalone Q4 revenue (FY 10-K minus 9M Q3 10-Q) for both current and prior fiscal years and compute YoY growth (%).</li>
  <li><strong>Q4 Margin (8 inputs across 2 filings):</strong> Back out standalone Q4 GAAP operating income and revenue for both years and compute YoY operating margin change (bps).</li>
  <li><strong>Q4 CapEx (2 Cash Flow inputs across 2 filings):</strong> Back out standalone Q4 cash CapEx share of full-year CapEx (%).</li>
  <li><strong>SBC FCF (4 inputs across 3 sections):</strong> Compute full-year SBC-adjusted Free Cash Flow margin: <code>(OCF − CapEx − SBC) / Revenue × 100</code>.</li>
  <li><strong>Leases (deep-footnote ASC 842):</strong> Locate the Operating Leases maturity schedule inside Item 8 Notes and compute imputed interest as a percentage of total undiscounted operating lease payments (excluding finance leases).</li>
</ul>
<footer>
  <span>Protocol: {payload["protocol"]} · {payload["issuers"]} issuers · {payload["filings"]} complete SEC filings · {payload["questions"]} questions · max_tokens={payload["max_tokens"]}</span>
  <a href="https://github.com/Bortlesboat/sec-filing-checks/blob/main/SOURCES.md">SEC sources ↗</a>
</footer>
</main>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    run_p = sub.add_parser("run", help="run one Anthropic model across all 10 dual-filing pairs")
    run_p.add_argument("--model", required=True)
    run_p.add_argument("--effort", choices=sorted(VALID_EFFORTS), default=None)
    run_p.add_argument("--out", type=Path, required=True)
    run_p.add_argument("--confirm-paid-api", action="store_true")
    run_p.add_argument("--resume", action="store_true")

    score_p = sub.add_parser("score", help="score one fpa-cross-filing-v1 run JSON")
    score_p.add_argument("run", type=Path)

    build_p = sub.add_parser(
        "build", help="rebuild fpa-cross-filing HTML, JSON, and README section"
    )
    build_p.add_argument("--check", action="store_true")

    args = parser.parse_args()
    if args.cmd == "run":
        collect_fpa(
            args.model,
            args.out,
            effort=args.effort,
            confirmation="paid-api" if args.confirm_paid_api else None,
            resume=args.resume,
        )
    elif args.cmd == "score":
        print(json.dumps(score_fpa_run(load_run(args.run)), indent=2))
    elif args.cmd == "build":
        artifacts = build_fpa_artifacts()
        for path, content in artifacts.items():
            if args.check:
                if not path.is_file() or path.read_text(encoding="utf-8") != content:
                    parser.error(
                        f"Stale {path.name}. Run python -m leaderboard.fpa_cross_filing build"
                    )
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
