"""Rebuild the README table and static leaderboard from recorded responses."""

import argparse
import json
from datetime import timezone

from sec_filing_checks import CASES, answer

from .protocol import ROOT, SYSTEM, VERSION, packets
from .score import PROVIDERS, decode, load_run, score, timestamp

REPO = ROOT.parent
START = "<!-- scores:start -->"
END = "<!-- scores:end -->"


def flatten(obj):
    """Keep display values as strings so JavaScript cannot round filed share counts."""
    out = {}
    for key, val in obj.items():
        if key == "inputs":
            for label, value in val.items():
                out[f"inputs.{label}"] = str(value)
        elif key == "periods" and isinstance(val, list):
            out[key] = " / ".join(map(str, val))
        else:
            out[key] = str(val)
    return out


def results():
    records = []
    seen = set()
    for path in sorted((ROOT / "runs").glob("*.json")):
        if not path.stem.replace("-", "").isalnum():
            raise ValueError(f"Unsafe run name {path.name}")
        run = load_run(path)
        if run.get("provider") == "manual":
            raise ValueError("Manual chat scores cannot be published as verified runs")
        stats = score(run)
        model, provider = run["model"], run["provider"]
        identity = (provider, model, run.get("digest"))
        if identity in seen:
            raise ValueError(f"Duplicate run for {identity}")
        seen.add(identity)
        if provider == "ollama":
            route = f"Ollama {run['runtime']} / {run['quantization']}"
        else:
            route = PROVIDERS[provider]
        submitted = decode(run)
        completed = max(timestamp(r) for r in run["responses"].values())
        records.append(
            {
                "model": model,
                "file": path.name,
                "route": route,
                "date": completed.astimezone(timezone.utc).date().isoformat(),
                "stats": stats,
                "predictions": {k: flatten(v) for k, v in submitted.items()},
            }
        )
    if not records:
        raise ValueError("No complete runs")
    return sorted(records, key=lambda r: (-r["stats"]["exact"], r["model"]))


def markdown(rows):
    table = [
        "| Model and responses | Served by | Exact / 100 | Inputs / 98 | Value / 98 | Cutoffs / 2 | Invalid |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in rows:
        s = r["stats"]
        link = f"[{r['model']}](leaderboard/runs/{r['file']})"
        table.append(
            f"| {link} | {r['route']} | **{s['exact']}** | {s['evidence']} | "
            f"{s['value_matches']} | {s['cutoffs']} | {len(s['unparsed'])} |"
        )
    return "\n".join(table)


def summary(rows):
    """Return aggregate counts for reuse without parsing the page or the logs."""
    runs = []
    for row in rows:
        stats = row["stats"]
        runs.append(
            {
                "model": row["model"],
                "provider": stats["provider"],
                "route": row["route"],
                "date": row["date"],
                "log": "leaderboard/runs/" + row["file"],
                "exact": stats["exact"],
                "inputs": stats["evidence"],
                "value": stats["value_matches"],
                "cutoffs": stats["cutoffs"],
                "invalid": len(stats["unparsed"]),
                "only_value_missed": len(stats["value_only_misses"]),
                "exact_by_category": stats["by_type"],
            }
        )
    totals = rows[0]["stats"]
    return {
        "protocol": VERSION,
        "filings": len(packets()),
        "questions": totals["total"],
        "numeric": totals["numeric_total"],
        "cutoffs": totals["cutoff_total"],
        "runs": runs,
    }


def build():
    rows = results()
    prompts = {
        acc: {
            "prompt": SYSTEM + "\n\n" + batch["prompt"],
            "hash": batch["sha256"],
            "ids": [q["id"] for q in batch["questions"]],
        }
        for acc, batch in packets().items()
    }
    cases = []
    for c in CASES:
        case = {
            k: c[k]
            for k in (
                "id",
                "category",
                "ticker",
                "url",
                "form",
                "question",
                "as_of",
                "section",
                "accepted_et",
            )
        }
        case["reference"] = flatten(answer(c))
        case["accession"] = c["accession"]
        case["expected"] = answer(c)
        cases.append(case)
    # Only inert data is embedded. Treat model output as untrusted text in the UI.
    payload = json.dumps(
        {"runs": rows, "cases": cases, "prompts": prompts, "protocol": VERSION},
        separators=(",", ":"),
        ensure_ascii=True,
    )
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    template = (ROOT / "board.html").read_text(encoding="utf-8")
    if template.count("__BENCHMARK__") != 1:
        raise ValueError("Missing data slot")
    readme = REPO / "README.md"
    content = readme.read_text(encoding="utf-8")
    if (
        content.count(START) != 1
        or content.count(END) != 1
        or content.index(START) > content.index(END)
    ):
        raise ValueError("Missing leaderboard markers")
    intro, tail = content.split(START)[0], content.split(END)[1]
    return {
        readme: intro + START + "\n" + markdown(rows) + "\n" + END + tail,
        REPO / "docs/index.html": template.replace("__BENCHMARK__", payload),
        REPO / "docs/results.json": json.dumps(summary(rows), indent=2) + "\n",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="verify generated files without writing"
    )
    args = parser.parse_args()
    for path, content in build().items():
        if args.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != content:
                parser.error(f"Stale {path.name}. Run python -m leaderboard.build")
        else:
            path.parent.mkdir(exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
