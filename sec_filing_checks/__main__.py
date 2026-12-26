"""Export SEC filing questions or grade an agent's JSON response offline."""

import argparse
import json
import sys
from decimal import InvalidOperation
from pathlib import Path

from . import CASES, answer, answers, parse_predictions, questions, report, select


def read_submission(filename):
    text = sys.stdin.read() if filename == "-" else Path(filename).read_text(encoding="utf-8-sig")
    return parse_predictions(text)


def demo():
    print(
        f"SEC Filing Checks | {len(CASES)} questions | "
        f"{len({c['accession'] for c in CASES})} filings\n"
    )
    for case in select(category="per_share"):
        result = answer(case)
        if result["status"] == "ok":
            detail = f"{result['value']:+.2f}% ({case['basis']})"
        else:
            detail = f"unavailable on {case['as_of']}, accepted {case['accepted_et'][:10]}"
        print(f"{case['id']:<15}{detail}")
    print("\nTry 'questions --id purr' to get a prompt or 'grade FILE' to check a run.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    filters = argparse.ArgumentParser(add_help=False)
    filters.add_argument("--ticker", help="one issuer, e.g. NVDA")
    filters.add_argument("--category", choices=sorted({c["category"] for c in CASES}))
    filters.add_argument("--id", dest="case_id", help="one case, e.g. mstr_basic")
    for name, help_text in [
        ("questions", "export prompts without the reference inputs"),
        ("answers", "print the answer key"),
        ("grade", "grade a JSON file or - for stdin"),
        ("compare", "compare two JSON submissions on the same questions"),
    ]:
        sub = commands.add_parser(name, parents=[filters], help=help_text)
        if name == "grade":
            sub.add_argument("file")
        if name == "compare":
            sub.add_argument("before")
            sub.add_argument("after")
    commands.add_parser("mcp", help="serve questions over stdio with the optional MCP SDK")
    args = parser.parse_args(argv)
    if args.command is None:
        demo()
        return 0
    if args.command == "mcp":
        try:
            from .server import serve
        except ModuleNotFoundError as exc:
            if exc.name != "mcp":
                raise
            parser.error('Install the MCP extra with python -m pip install ".[mcp]"')
        serve()
        return 0

    try:
        cases = select(ticker=args.ticker, category=args.category, case_id=args.case_id)
        if args.command == "questions":
            data = questions(cases)
        elif args.command == "answers":
            data = answers(cases)
        elif args.command == "grade":
            data = report(read_submission(args.file), cases)
        else:
            if args.before == args.after == "-":
                parser.error("Only one submission can use stdin")
            before = report(read_submission(args.before), cases)
            after = report(read_submission(args.after), cases)
            ids = {c["id"] for c in cases}
            failed_before = ids.intersection(before["errors"])
            failed_after = ids.intersection(after["errors"])
            data = {
                "before": before,
                "after": after,
                "fixed": sorted(failed_before - failed_after),
                "regressed": sorted(failed_after - failed_before),
            }
    except (OSError, ValueError, InvalidOperation, RecursionError) as exc:
        parser.error(str(exc))

    print(json.dumps(data, indent=2))
    if args.command == "grade":
        return int(not data["ok"])
    if args.command == "compare":
        extra_ids = (before["errors"].keys() | after["errors"].keys()) - ids
        return int(bool(data["regressed"] or extra_ids))
    return 0


if __name__ == "__main__":
    sys.exit(main())
