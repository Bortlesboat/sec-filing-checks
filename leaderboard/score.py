"""Validate a complete run and score it with SEC Filing Checks."""

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import datetime
from decimal import InvalidOperation
from pathlib import Path

from sec_filing_checks import CASES, answers, grade, parse_predictions

from .protocol import VERSION, packets
from .providers import HOSTED, matches_served, openrouter_settings

PROVIDERS = {
    "ollama": "Ollama",
    "openrouter": "OpenRouter",
    "horde": "AI Horde",
    "manual": "Unverified chat",
    **{route: spec.name for route, spec in HOSTED.items()},
}


def check_contributor(name):
    if not isinstance(name, str) or not re.fullmatch(
        r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}", name
    ):
        raise ValueError("Use a public GitHub handle without the @ prefix")


def timestamp(row):
    when = datetime.fromisoformat(row["at"].replace("Z", "+00:00"))
    if when.tzinfo is None:
        raise ValueError("Response timestamps must include the UTC offset")
    return when


def validate_run(run, batches):
    if not isinstance(run, dict) or run.get("protocol") != VERSION:
        raise ValueError("Unknown evaluation protocol")
    provider = run["provider"]
    model = run["model"]
    if provider not in PROVIDERS or not isinstance(model, str):
        raise ValueError("Invalid provider or model")
    fields = {"protocol", "model", "provider", "responses"}
    receipt = {"prompt_sha256", "text", "finish", "at"}
    if "contributor" in run and provider != "manual":
        check_contributor(run["contributor"])
        fields.add("contributor")
    if provider in HOSTED:
        settings = HOSTED[provider].settings(model)
        if any(run.get(k) != v for k, v in settings.items()):
            raise ValueError("Missing or incorrect account declaration or reasoning setting")
        fields.update(settings)
    elif not re.fullmatch(r"[A-Za-z0-9._:/-]{1,120}", model):
        raise ValueError("Invalid provider or model")
    if provider == "ollama":
        fields.update({"runtime", "digest", "quantization"})
        if not re.fullmatch(r"[0-9a-f]{64}", run["digest"]):
            raise ValueError("Missing Ollama weight digest")
        if not all(
            re.fullmatch(r"[A-Za-z0-9._-]{1,64}", run[k]) for k in ("runtime", "quantization")
        ):
            raise ValueError("Missing Ollama runtime or quantization")
    elif provider == "openrouter":
        if not model.endswith(":free"):
            raise ValueError("Expected a named free route")
        settings = openrouter_settings(model)
        if any(run.get(k) != v for k, v in settings.items()):
            raise ValueError("Missing or incorrect OpenRouter reasoning setting")
        fields.update(settings)
    if provider not in {"ollama", "manual"}:
        receipt.update({"served_model", "backend"})
    if provider == "openrouter":
        receipt.add("cost_usd")
    if run.keys() != fields:
        raise ValueError("Unexpected or missing run metadata")
    if run["responses"].keys() != batches.keys():
        raise ValueError(f"Expected one response for each of {len(batches)} filings")
    for acc, packet in batches.items():
        row = run["responses"][acc]
        if row["prompt_sha256"] != packet["sha256"]:
            raise ValueError(f"Prompt changed for {acc}")
        allowed = {"manual"} if provider == "manual" else {"stop", "length", "content_filter"}
        if not isinstance(row["text"], str) or row["finish"] not in allowed:
            raise ValueError(f"Missing completion receipt for {acc}")
        timestamp(row)
        if "omitted_sha256" in row and (
            row["finish"] != "length"
            or row["text"]
            or not re.fullmatch(r"[0-9a-f]{64}", row["omitted_sha256"])
        ):
            raise ValueError(f"Invalid truncation receipt for {acc}")
        if row.keys() - receipt - {"omitted_sha256"}:
            raise ValueError(f"Unexpected receipt metadata for {acc}")
        if provider == "openrouter" and (type(row["cost_usd"]) is not int or row["cost_usd"] != 0):
            raise ValueError("Expected a zero cost receipt")
        if provider in HOSTED:
            if row.get("backend") != PROVIDERS[provider] or not matches_served(
                provider, model, row.get("served_model")
            ):
                raise ValueError(f"Wrong route or missing provider for {acc}")
        elif provider in {"horde", "openrouter"}:
            valid = {model, model.removesuffix(":free")} if provider == "openrouter" else {model}
            if row["served_model"] not in valid or not row["backend"]:
                raise ValueError(f"Wrong route or missing provider for {acc}")


def unpack(text, questions):
    """Expand a compact reply. No numeric repairs, scale conversions or calculations."""
    text = text.strip()
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    try:
        raw = parse_predictions(fence.group(1) if fence else text)
    except (ValueError, InvalidOperation, RecursionError):
        return {}
    ids = {q["id"] for q in questions}
    if not isinstance(raw, dict) or raw.keys() - ids - {"accession"}:
        return {}
    result = {}
    for q in questions:
        name = q["id"]
        if name not in raw:
            continue
        value = raw[name]
        if value is None:
            result[name] = {"status": "unavailable"}
            continue
        per_share = q["category"] == "per_share"
        if not isinstance(value, list) or len(value) != (5 if per_share else 4):
            continue
        periods, inputs, unit, number = value[:4]
        if not isinstance(inputs, list) or len(inputs) != len(q["input_keys"]):
            continue
        result[name] = {
            "status": "ok",
            "accession": raw.get("accession"),
            "periods": periods,
            "inputs": dict(zip(q["input_keys"], inputs, strict=True)),
            "unit": unit,
            "value": number,
        }
        if per_share:
            result[name]["basis"] = value[4]
    return result


def public_response(row, questions):
    """Keep a checksum in place of unparseable output cut off mid-generation."""
    if row["finish"] == "length" and row["text"] and not unpack(row["text"], questions):
        return {
            **row,
            "text": "",
            "omitted_sha256": hashlib.sha256(row["text"].encode()).hexdigest(),
        }
    return row


def decode(run):
    batches = packets()
    validate_run(run, batches)
    predictions = {}
    for acc, packet in batches.items():
        predictions.update(unpack(run["responses"][acc]["text"], packet["questions"]))
    return predictions


def score(run):
    predictions = decode(run)
    errors = grade(predictions)
    expected = answers()
    numeric = {name for name, row in expected.items() if row["status"] == "ok"}
    cutoff = expected.keys() - numeric
    passed = expected.keys() - errors.keys()
    arithmetic = sorted(name for name in numeric if errors.get(name) == ["value"])
    value_matches = sum(
        name in predictions
        and predictions[name]["status"] == "ok"
        and not {"unit", "value"}.intersection(errors.get(name, []))
        for name in numeric
    )
    by_type = Counter(c["category"] for c in CASES if c["id"] in passed)
    return {
        "model": run["model"],
        "provider": run["provider"],
        "exact": len(passed),
        "total": len(expected),
        "evidence": len(numeric & passed) + len(arithmetic),
        "value_matches": value_matches,
        "numeric_total": len(numeric),
        "cutoffs": len(cutoff & passed),
        "cutoff_total": len(cutoff),
        "value_only_misses": arithmetic,
        "by_type": {k: by_type[k] for k in sorted({c["category"] for c in CASES})},
        "unparsed": sorted(expected.keys() - predictions.keys()),
        "errors": errors,
    }


def load_run(path):
    return parse_predictions(path.read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(score(load_run(args.run)), indent=2))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, InvalidOperation) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
