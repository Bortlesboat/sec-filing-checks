"""Exact arithmetic and strict JSON grading for the public cases."""

import json
import math
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction

from .catalog import CASES


def calculate(operation, inputs):
    """Evaluate named operations as rational numbers, rounding only once."""
    nums = [Fraction(str(value)) for _, value in inputs]
    match operation:
        case "sum":
            result = sum(nums)
        case "difference":
            x, y = nums
            result = x - y
        case "ratio" | "ratio_pct":
            x, y = nums
            result = x / y * (100 if operation == "ratio_pct" else 1)
        case "growth":
            prior, current = nums
            result = (current / prior - 1) * 100
        case "per_share" | "margin_bps":
            a, b, c, d = nums
            prior, current = a / b, c / d
            if operation == "per_share":
                result = (current / prior - 1) * 100
            else:
                result = (current - prior) * 10_000
        case _:
            raise ValueError(f"Unknown operation {operation}")
    # Integer division keeps ties exact, even for repeating decimals.
    cents, remainder = divmod(abs(result.numerator) * 100, result.denominator)
    cents += 2 * remainder >= result.denominator
    if result < 0:
        cents = -cents
    return cents // 100 if cents % 100 == 0 else cents / 100


def answer(case):
    if datetime.fromisoformat(case["accepted_et"]).date() > date.fromisoformat(case["as_of"]):
        return {"status": "unavailable"}
    expected = {
        "status": "ok",
        "accession": case["accession"],
        "periods": list(case["periods"]),
        "inputs": dict(case["inputs"]),
        "unit": case["unit"],
        "value": calculate(case["operation"], case["inputs"]),
    }
    if "basis" in case:
        expected["basis"] = case["basis"]
    return expected


def answers(cases=CASES):
    return {case["id"]: answer(case) for case in cases}


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Duplicate key {key}")
        obj[key] = value
    return obj


def invalid_constant(value):
    raise ValueError(f"Invalid JSON number {value}")


def parse_predictions(text):
    return json.loads(
        text, object_pairs_hook=unique, parse_constant=invalid_constant, parse_float=Decimal
    )


def mismatches(expected, actual, path=""):
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in sorted(expected.keys() | actual.keys()):
            field = f"{path}.{key}" if path else key
            if key not in expected or key not in actual:
                yield field
            else:
                yield from mismatches(expected[key], actual[key], field)
    elif type(expected) in (int, float):
        if (
            type(actual) not in (int, float, Decimal)
            or (type(actual) is float and not math.isfinite(actual))
            or (type(actual) is Decimal and not actual.is_finite())
            or Decimal(str(expected)) != Decimal(str(actual))
        ):
            yield path
    elif actual != expected:
        yield path


def grade(submitted, cases=CASES):
    """Return failing fields by case. Extra IDs fail even if all selected IDs match."""
    if not isinstance(submitted, dict):
        raise ValueError("Expected a JSON object keyed by case id")
    if not cases:
        raise ValueError("No cases selected")
    errors = {}
    for name, expected in answers(cases).items():
        if not isinstance(submitted.get(name), dict):
            errors[name] = ["missing or invalid answer"]
        elif fields := list(mismatches(expected, submitted[name])):
            errors[name] = fields
    for name in sorted(submitted.keys() - {case["id"] for case in cases}):
        errors[name] = ["unexpected case"]
    return errors


def report(submitted, cases=CASES):
    errors = grade(submitted, cases)
    passed = sum(case["id"] not in errors for case in cases)
    return {"passed": passed, "total": len(cases), "ok": not errors, "errors": errors}
