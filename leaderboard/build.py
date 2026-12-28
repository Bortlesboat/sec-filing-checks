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


def reviewed(folder):
    for path in sorted((ROOT / folder).glob("*.json")):
        if not path.stem.replace("-", "").isalnum():
            raise ValueError(f"Unsafe run name {path.name}")
        run = load_run(path)
        if run.get("provider") == "manual":
            raise ValueError("Manual chat scores cannot be published as verified runs")
        stats = score(run)
        model, provider = run["model"], run["provider"]
        identity = (provider, model, run.get("digest"))
        completed = max(timestamp(r) for r in run["responses"].values())
        info = {"date": completed.astimezone(timezone.utc).date().isoformat()}
        # A redacted, unfinished answer had visible text. Count only empty responses.
        empty = sum(
            row["finish"] == "length" and not row["text"] and "omitted_sha256" not in row
            for row in run["responses"].values()
        )
        if empty:
            info["empty_at_limit"] = empty
        for field in ("contributor", "declared_access", "reasoning_effort"):
            if field in run:
                info[field] = run[field]
        yield path, identity, run, stats, info


def results():
    records = {}
    receipts = {}
    for path, identity, run, stats, info in reviewed("runs"):
        provider, model, _ = identity
        if identity in records:
            raise ValueError(f"Duplicate run for {identity}")
        receipts[identity] = [run["responses"]]
        if provider == "ollama":
            route = f"Ollama {run['runtime']} / {run['quantization']}"
        else:
            route = PROVIDERS[provider]
        submitted = decode(run)
        records[identity] = {
            "model": model,
            "file": path.name,
            "route": route,
            **info,
            "stats": stats,
            "predictions": {k: flatten(v) for k, v in submitted.items()},
        }
    if not records:
        raise ValueError("No complete runs")
    # Keep reruns visible without selecting the best score or changing the ranking.
    for path, identity, run, stats, info in reviewed("replications"):
        if identity not in records:
            raise ValueError(f"No matching primary run for {path.name}")
        if run["responses"] in receipts[identity]:
            raise ValueError(f"Copied response log in {path.name}")
        receipts[identity].append(run["responses"])
        records[identity].setdefault("replications", []).append(
            {**info, "file": path.name, "exact": stats["exact"]}
        )
    return sorted(records.values(), key=lambda r: (-r["stats"]["exact"], r["model"]))


def credit(row):
    handle = row.get("contributor")
    return f" by [@{handle}](https://github.com/{handle})" if handle else ""


def markdown(rows):
    table = [
        "| Model and responses | Served by | Exact / 100 | Inputs / 98 | Value / 98 | Cutoffs / 2 | Invalid |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in rows:
        s = r["stats"]
        link = f"[{r['model']}](leaderboard/runs/{r['file']})" + credit(r)
        route = r["route"]
        if s["provider"] in {"openrouter", "anthropic"} and r.get("reasoning_effort") not in (
            None,
            "none",
            "provider-default",
        ):
            route += f" · {r['reasoning_effort']} reasoning"
        if r.get("empty_at_limit"):
            route += f"<br>Empty at token limit on {r['empty_at_limit']}/{len(packets())} filings"
        for replica in r.get("replications", []):
            link += (
                f"<br>[Rerun {replica['exact']}/100](leaderboard/replications/{replica['file']})"
            )
            link += credit(replica)
        table.append(
            f"| {link} | {route} | **{s['exact']}** | {s['evidence']} | "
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
                **{
                    k: row[k]
                    for k in (
                        "contributor",
                        "declared_access",
                        "reasoning_effort",
                        "empty_at_limit",
                    )
                    if k in row
                },
            }
        )
        if row.get("replications"):
            runs[-1]["replications"] = [
                {**r, "log": "leaderboard/replications/" + r["file"]} for r in row["replications"]
            ]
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
