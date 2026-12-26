"""Build the public questions and reference inputs from transcribed filing tables."""

import json
from pathlib import Path

DATA = Path(__file__).with_name("data")
SOURCE_FIELDS = ("ticker", "company", "form", "accession", "url", "accepted_et")
INSTRUCTIONS = (
    "Use only the linked filing and index for each question. Return one JSON object "
    "keyed by id. If the filing had not been accepted by the end of as_of in New York, "
    'return only {"status":"unavailable"} for that id. Otherwise return status "ok", '
    "accession (dashed), periods (array of observation or fiscal end dates in YYYY-MM-DD "
    "format, earliest first), inputs (object using exactly input_keys), unit (copy it) "
    "and value (a number). Use whole USD, shares and tokens, except for reported EPS "
    "in USD per share. Use the table values in this filing, including signs and any "
    "restated prior periods. Calculate before rounding. Round only the final value to "
    "two decimal places, ties away from zero. Use 1.23 for 1.23% and 100 for one "
    "percentage point in basis points. For per_share cases also supply basis as one of "
    "common_outstanding, issuer_basic, assumed_diluted, weighted_average_diluted. "
    "For those cases give the percentage change in the per-share ratio from the "
    "earlier date to the later date. Use token counts or USD net income as the numerators."
)


def read_rows(name):
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def source(row):
    return {key: row[key] for key in SOURCE_FIELDS}


def per_share_cases():
    for row in read_rows("per_share"):
        first, last = row["numerators"]
        start, end = row["shares"]
        yield {
            **source(row),
            **{k: row[k] for k in ("id", "as_of", "question", "basis", "periods", "section")},
            "category": "per_share",
            "unit": "pct",
            "operation": "per_share",
            "inputs": [
                ("prior_numerator", first),
                ("prior_shares", start),
                ("current_numerator", last),
                ("current_shares", end),
            ],
        }


def treasury_cases():
    for row in read_rows("treasuries"):
        for case in row["cases"]:
            yield {
                **source(row),
                "section": row["section"],
                "category": "treasury",
                "as_of": row["accepted_et"][:10],
                **case,
            }


def statement_cases(row):
    """Apply the same five questions to one issuer's statement in printed units."""
    start, end = row["periods"]
    revenue = row["revenue_label"]
    profit = row["profit_label"]
    prior_sales, sales = (n * row["usd_scale"] for n in row["revenue"])
    prior_profit, earnings = (n * row["usd_scale"] for n in row["profit"])
    prior_shares, shares = (n * row["share_scale"] for n in row["diluted_shares"])
    prior_eps, eps = row["diluted_eps"]
    years = f"the fiscal years ending {start} and {end}"
    section = "Consolidated income statement"

    def case(metric, question, operation, unit, inputs, *, locator=section, periods=None):
        return {
            **source(row),
            "id": f"{row['ticker'].lower()}_{metric}",
            "category": "statements",
            "section": locator,
            "as_of": row["accepted_et"][:10],
            "periods": periods or [start, end],
            "question": question,
            "operation": operation,
            "unit": unit,
            "inputs": inputs,
        }

    yield case(
        "revenue",
        f"What was the percentage change in {revenue} between {years}?",
        "growth",
        "pct",
        [("prior_revenue_usd", prior_sales), ("current_revenue_usd", sales)],
    )
    yield case(
        "margin",
        f"How many basis points did {profit} as a share of {revenue} change between "
        f"{years}? Use later margin minus earlier margin.",
        "margin_bps",
        "bps",
        [
            ("prior_profit_usd", prior_profit),
            ("prior_revenue_usd", prior_sales),
            ("current_profit_usd", earnings),
            ("current_revenue_usd", sales),
        ],
    )
    yield case(
        "shares",
        f"What was the percentage change in the consolidated weighted-average share "
        f"count used for GAAP diluted EPS between {years}?",
        "growth",
        "pct",
        [("prior_shares", prior_shares), ("current_shares", shares)],
        locator=row.get("shares_section", section),
    )
    yield case(
        "eps",
        f"What was the signed dollar change in reported GAAP diluted EPS between {years}? "
        "Use total earnings including discontinued operations, later EPS minus earlier EPS.",
        "difference",
        "USD/share",
        [("current_eps", eps), ("prior_eps", prior_eps)],
    )
    yield case(
        "mix",
        f"For the fiscal year ending {end}, what was {row['component_label']} as a "
        f"percentage of {revenue}?",
        "ratio_pct",
        "pct",
        [("component_usd", row["component"] * row["usd_scale"]), ("revenue_usd", sales)],
        periods=[end],
    )


CASES = [*per_share_cases(), *treasury_cases()]
for statement in read_rows("statements"):
    CASES.extend(statement_cases(statement))


def select(*, ticker=None, category=None, case_id=None):
    cases = [
        c
        for c in CASES
        if (not ticker or c["ticker"] == ticker.upper())
        and (not category or c["category"] == category)
        and (not case_id or c["id"] == case_id)
    ]
    if not cases:
        raise ValueError("No matching cases")
    return cases


def questions(cases=CASES):
    prompts = []
    for case in cases:
        keys = ("id", "ticker", "company", "form", "category", "question", "as_of", "url", "unit")
        prompt = {key: case[key] for key in keys}
        prompt["index"] = case["url"].rsplit("/", 1)[0] + "/" + case["accession"] + "-index.htm"
        prompt["input_keys"] = [key for key, _ in case["inputs"]]
        prompts.append(prompt)
    return {"instructions": INSTRUCTIONS, "cases": prompts}
