"""One stateless request per accession. The model never receives the answer key."""

import hashlib
import json
from pathlib import Path

from sec_filing_checks import CASES, questions

ROOT = Path(__file__).resolve().parent
VERSION = "filing-tables-v1"
SYSTEM = (
    "Respond accurately and concisely in plain text. Follow the requested output format. "
    "For text transformations and exact-output requests, return only the requested text. "
    "State uncertainty when facts are unknown."
)
LIMIT = 1536
TEMPERATURE = 0.2
RULES = """Answer all questions using only the supplied SEC filing data. Return a single JSON object without prose or Markdown. Include an "accession" key with the dashed filing number. Each other key is a question ID.
For each ID return [[period end dates as YYYY-MM-DD strings], [numeric inputs in the listed order], "unit", numeric result]. For per_share questions only, append a fifth element, the share basis string. Allowed bases are common_outstanding, issuer_basic, assumed_diluted, weighted_average_diluted.
If this filing was not yet accepted by the end of that question's as_of day in New York, return null for that ID instead.
Use the requested observation or fiscal end dates, earliest first. For a single date give a one-element date list. Normalize inputs to whole USD, shares and tokens, except EPS in USD per share. Parentheses denote losses. Use unrounded inputs. For per_share calculate the percentage change in the per-share ratio, using tokens or net income as numerators. Use 1.23 for 1.23% and 100 basis points per percentage point. Round only the final result to two decimals, ties away from zero.
Example of format only: {"accession":"0000000000-00-000000","demo":[["2020-12-31","2021-12-31"],[400,450],"pct",12.5]}"""


def packets():
    evidence = json.loads((ROOT / "evidence.json").read_text(encoding="utf-8"))
    prompts = questions()["cases"]
    groups = {}
    for case, q in zip(CASES, prompts, strict=True):
        acc = case["accession"]
        group = groups.setdefault(acc, {"questions": [], "accepted": case["accepted_et"]})
        if group["accepted"] != case["accepted_et"]:
            raise ValueError(f"Inconsistent acceptance timestamp for {acc}")
        group["questions"].append(q)
    if groups.keys() != evidence.keys():
        raise ValueError("Filing inventory differs from the evidence file")
    batches = {}
    for acc in sorted(groups):
        qs = groups[acc]["questions"]
        issuer = qs[0]
        lines = [
            RULES,
            "",
            f"{issuer['company']} ({issuer['ticker']}) {issuer['form']} | {acc}",
            f"Accepted ET {groups[acc]['accepted']}",
            *evidence[acc],
            "",
            "ID | type | as_of | unit | input order | question",
        ]
        for q in qs:
            lines.append(
                " | ".join(
                    [
                        q["id"],
                        q["category"],
                        q["as_of"],
                        q["unit"],
                        ", ".join(q["input_keys"]),
                        q["question"],
                    ]
                )
            )
        prompt = "\n".join(lines)
        fingerprint = hashlib.sha256((SYSTEM + "\n" + prompt).encode()).hexdigest()
        batches[acc] = {"prompt": prompt, "sha256": fingerprint, "questions": qs}
    return batches


if __name__ == "__main__":
    print(
        json.dumps(
            {
                "system": SYSTEM,
                "max_tokens": LIMIT,
                "temperature": TEMPERATURE,
                "prompts": {acc: batch["prompt"] for acc, batch in packets().items()},
            },
            indent=2,
            ensure_ascii=True,
        )
    )
