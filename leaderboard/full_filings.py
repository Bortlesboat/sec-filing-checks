"""Full-filing extraction benchmark (full-filings-v1) on complete SEC HTML filings.

Unlike filing-tables-v1, which supplies pre-curated table excerpts, this track
sends the complete plain-text conversion of each SEC 10-K, 10-Q, or 8-K
(cover page through signatures, ~7k-216k tokens per filing) and grades the
exact same 100 deterministic SEC Filing Checks questions.
"""

import argparse
import gzip
import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from sec_filing_checks import CASES, answers, grade

from .protocol import RULES, SYSTEM
from .providers import ANTHROPIC_TEMPERATURE_MODELS, ANTHROPIC_VERSION, HOSTED, matches_served
from .run import ANTHROPIC_STOP, request
from .score import load_run, public_response, timestamp, unpack

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
CACHE_DIR = REPO / ".cache" / "sec_filings"
RAW_RUNS_DIR = ROOT / "raw_runs"
RAW_VERSION = "full-filings-v1"
RAW_LIMIT = 4096
DEFAULT_SEC_UA = "SecFilingChecks benchmark@sec-filing-checks.org"
RAW_START = "<!-- raw-scores:start -->"
RAW_END = "<!-- raw-scores:end -->"


class SecHtmlToText(HTMLParser):
    """Stdlib HTML-to-text converter preserving SEC table rows and printed units."""

    BLOCK_TAGS = frozenset(
        {
            "p",
            "div",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "li",
            "br",
            "hr",
            "section",
            "article",
            "header",
            "footer",
            "tr",
        }
    )
    CELL_TAGS = frozenset({"td", "th"})
    SKIP_TAGS = frozenset({"script", "style", "ix:header", "head", "title"})

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.in_cell = 0
        self.in_row = False
        self.out = []
        self.cell_buf = []
        self.row_cells = []

    def handle_starttag(self, tag, attrs):
        del attrs
        t = tag.lower()
        if t in self.SKIP_TAGS or t.endswith((":header", ":hidden")):
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if t == "tr":
            self.in_row = True
            self.row_cells = []
        elif t in self.CELL_TAGS:
            self.in_cell += 1
            self.cell_buf = []
        elif t in self.BLOCK_TAGS and not self.in_row:
            self.out.append("\n")

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in self.SKIP_TAGS or t.endswith((":header", ":hidden")):
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if self.skip_depth:
            return
        if t in self.CELL_TAGS and self.in_cell:
            self.in_cell -= 1
            cell_txt = " ".join("".join(self.cell_buf).replace("\xa0", " ").split())
            if cell_txt:
                self.row_cells.append(cell_txt)
            self.cell_buf = []
        elif t == "tr" and self.in_row:
            self.in_row = False
            if self.row_cells:
                merged = []
                i = 0
                while i < len(self.row_cells):
                    c = self.row_cells[i]
                    if c == "$" and i + 1 < len(self.row_cells):
                        merged.append("$" + self.row_cells[i + 1])
                        i += 2
                    elif c in {"%", ")"} and merged:
                        merged[-1] = merged[-1] + c
                        i += 1
                    elif c == "(" and i + 1 < len(self.row_cells):
                        merged.append("(" + self.row_cells[i + 1])
                        i += 2
                    else:
                        merged.append(c)
                        i += 1
                self.out.append("\n" + " | ".join(merged) + "\n")
            self.row_cells = []
        elif t in self.BLOCK_TAGS and not self.in_row:
            self.out.append("\n")

    def handle_data(self, data):
        if self.skip_depth:
            return
        if self.in_cell:
            self.cell_buf.append(data)
        else:
            self.out.append(data)

    def text(self):
        raw = "".join(self.out).replace("\xa0", " ")
        lines = [" ".join(line.split()) for line in raw.splitlines()]
        return "\n".join(line for line in lines if line)


def parse_filing_html(raw_html):
    """Strip hidden XBRL/comments and convert one SEC HTML document to plain text."""
    cleaned = re.sub(
        r"(?is)<!--.*?-->|<ix:header\b.*?</ix:header>|<ix:hidden\b.*?</ix:hidden>",
        "",
        raw_html,
    )
    parser = SecHtmlToText()
    parser.feed(cleaned)
    return parser.text()


def filing_groups():
    """Group all 100 cases by accession number in canonical order."""
    from sec_filing_checks import questions

    prompts = questions()["cases"]
    groups = {}
    for case, q in zip(CASES, prompts, strict=True):
        acc = case["accession"]
        group = groups.setdefault(
            acc,
            {
                "questions": [],
                "accepted": case["accepted_et"],
                "url": case["url"],
                "ticker": case["ticker"],
                "company": case["company"],
                "form": case["form"],
            },
        )
        if group["accepted"] != case["accepted_et"] or group["url"] != case["url"]:
            raise ValueError(f"Inconsistent filing metadata for {acc}")
        group["questions"].append(q)
    return dict(sorted(groups.items()))


def load_filing_text(acc, url, *, cache_dir=CACHE_DIR, user_agent=DEFAULT_SEC_UA):
    """Read cached plain-text SEC filing or fetch it once into .cache/sec_filings/."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    raw_path = cache_dir / f"{acc}.htm"
    clean_path = cache_dir / f"{acc}.clean.txt"
    if not raw_path.exists():
        req = urllib.request.Request(
            url, headers={"User-Agent": user_agent, "Accept-Encoding": "gzip"}
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                data = gzip.decompress(data)
        raw_path.write_bytes(data)
        time.sleep(0.35)
    raw_bytes = raw_path.read_bytes()
    html_sha = hashlib.sha256(raw_bytes).hexdigest()
    if clean_path.exists():
        text = clean_path.read_text(encoding="utf-8")
    else:
        text = parse_filing_html(raw_bytes.decode("utf-8", errors="replace"))
        clean_path.write_text(text, encoding="utf-8")
    return text, html_sha


def raw_packets(*, cache_dir=CACHE_DIR, user_agent=DEFAULT_SEC_UA):
    """Build one stateless full-filing prompt per SEC accession."""
    batches = {}
    for acc, info in filing_groups().items():
        filing_text, html_sha = load_filing_text(
            acc, info["url"], cache_dir=cache_dir, user_agent=user_agent
        )
        lines = [
            RULES,
            "",
            f"{info['company']} ({info['ticker']}) {info['form']} | {acc}",
            f"Accepted ET {info['accepted']}",
            "",
            "ID | type | as_of | unit | input order | question",
        ]
        for q in info["questions"]:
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
        lines.extend(["", "--- BEGIN COMPLETE SEC FILING TEXT ---", filing_text])
        prompt = "\n".join(lines)
        fingerprint = hashlib.sha256((SYSTEM + "\n" + prompt).encode()).hexdigest()
        batches[acc] = {
            "prompt": prompt,
            "sha256": fingerprint,
            "html_sha256": html_sha,
            "chars": len(filing_text),
            "questions": info["questions"],
        }
    return batches


def anthropic_raw_chat(model, prompt, connection):
    """Send one full-filing Messages API request to Anthropic and strip thinking blocks."""
    endpoint, key = connection
    effort = HOSTED["anthropic"].settings(model)["reasoning_effort"]
    body = {
        "model": model,
        "system": SYSTEM,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": RAW_LIMIT,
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


def validate_raw_run(run, groups=None):
    """Validate structure, metadata, and completeness of a full-filings-v1 run log."""
    if groups is None:
        groups = filing_groups()
    if not isinstance(run, dict) or run.get("protocol") != RAW_VERSION:
        raise ValueError("Unknown full-filing protocol")
    provider = run.get("provider")
    model = run.get("model")
    if provider != "anthropic" or model not in HOSTED["anthropic"].models:
        raise ValueError("Unsupported provider or model for full-filings-v1")
    settings = HOSTED["anthropic"].settings(model)
    if any(run.get(k) != v for k, v in settings.items()):
        raise ValueError("Missing or mismatched Anthropic settings")
    expected_keys = {"protocol", "provider", "model", "max_tokens", "responses", *settings}
    if run.keys() != expected_keys or run.get("max_tokens") != RAW_LIMIT:
        raise ValueError("Unexpected or missing full-filing run metadata")
    if run["responses"].keys() != groups.keys():
        raise ValueError(f"Expected one response for each of {len(groups)} filings")
    allowed_row = {
        "prompt_sha256",
        "html_sha256",
        "filing_chars",
        "text",
        "finish",
        "at",
        "served_model",
        "backend",
        "input_tokens",
        "output_tokens",
        "omitted_sha256",
    }
    for acc, row in run["responses"].items():
        if row["finish"] not in {"stop", "length", "content_filter"}:
            raise ValueError(f"Invalid finish state for {acc}")
        timestamp(row)
        if not re.fullmatch(r"[0-9a-f]{64}", str(row.get("prompt_sha256", ""))):
            raise ValueError(f"Missing prompt SHA-256 for {acc}")
        if not re.fullmatch(r"[0-9a-f]{64}", str(row.get("html_sha256", ""))):
            raise ValueError(f"Missing HTML SHA-256 for {acc}")
        if row.get("backend") != "Anthropic" or not matches_served(
            "anthropic", model, row.get("served_model")
        ):
            raise ValueError(f"Unexpected served model or backend for {acc}")
        if row.keys() - allowed_row:
            raise ValueError(f"Unexpected receipt metadata for {acc}")


def score_raw_run(run):
    """Decode and score one full-filings-v1 run against all 100 SEC Filing Checks."""
    groups = filing_groups()
    validate_raw_run(run, groups)
    predictions = {}
    total_in = 0
    total_out = 0
    for acc, info in groups.items():
        row = run["responses"][acc]
        total_in += int(row.get("input_tokens") or 0)
        total_out += int(row.get("output_tokens") or 0)
        predictions.update(unpack(row["text"], info["questions"]))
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
    by_ticker = {}
    for c in CASES:
        t = by_ticker.setdefault(c["ticker"], {"passed": 0, "total": 0})
        t["total"] += 1
        if c["id"] in passed:
            t["passed"] += 1
    return {
        "model": run["model"],
        "provider": run["provider"],
        "reasoning_effort": run["reasoning_effort"],
        "exact": len(passed),
        "total": len(expected),
        "evidence": len(numeric & passed) + len(arithmetic),
        "value_matches": value_matches,
        "numeric_total": len(numeric),
        "cutoffs": len(cutoff & passed),
        "cutoff_total": len(cutoff),
        "invalid": len(expected.keys() - predictions.keys()),
        "value_only_misses": arithmetic,
        "by_type": {k: by_type[k] for k in sorted({c["category"] for c in CASES})},
        "by_ticker": dict(sorted(by_ticker.items())),
        "input_tokens": total_in,
        "output_tokens": total_out,
        "errors": errors,
    }


def collect_raw(model, path, *, confirmation=None, resume=False, interval=2.5):
    """Run one Anthropic model across all 23 complete raw SEC filings."""
    spec = HOSTED["anthropic"]
    connection = spec.connection(confirmation)
    batches = raw_packets()
    meta = {
        "protocol": RAW_VERSION,
        "provider": "anthropic",
        "model": model,
        "max_tokens": RAW_LIMIT,
        **spec.settings(model),
    }
    temp = path.with_suffix(path.suffix + ".part")
    if temp.exists():
        raise ValueError("Inspect the interrupted .part file before resuming")
    if resume and path.exists():
        run = load_run(path)
        if {k: v for k, v in run.items() if k != "responses"} != meta:
            raise ValueError("Saved full-filing run settings differ")
    else:
        run = {**meta, "responses": {}}
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as out:
            json.dump(run, out, indent=2)
    for i, (acc, batch) in enumerate(batches.items(), 1):
        if acc in run["responses"]:
            continue
        if run["responses"]:
            time.sleep(interval)
        for attempt in range(4):
            try:
                result = anthropic_raw_chat(model, batch["prompt"], connection)
                break
            except urllib.error.HTTPError as exc:
                if exc.code in {429, 500, 502, 503, 529} and attempt < 3:
                    delay = exc.headers.get("Retry-After", "")
                    wait_s = int(delay) if delay.isdigit() else 15 * (attempt + 1)
                    time.sleep(min(wait_s, 90))
                    continue
                raise
        cleaned = public_response(
            {
                "text": result["text"],
                "finish": result["finish"],
                "served_model": result["served_model"],
                "backend": result["backend"],
            },
            batch["questions"],
        )
        run["responses"][acc] = {
            "prompt_sha256": batch["sha256"],
            "html_sha256": batch["html_sha256"],
            "filing_chars": batch["chars"],
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "input_tokens": result["input_tokens"],
            "output_tokens": result["output_tokens"],
            **cleaned,
        }
        with temp.open("x", encoding="utf-8") as out:
            json.dump(run, out, indent=2)
            out.write("\n")
        temp.replace(path)
        print(
            f"{i}/{len(batches)} {acc} {result['finish']} "
            f"in={result['input_tokens']:,} out={result['output_tokens']:,}",
            flush=True,
        )


def build_raw_artifacts(*, raw_dir=RAW_RUNS_DIR, tables_runs_dir=ROOT / "runs"):
    """Build docs/full-filings.json, docs/full-filings.html, and README comparison table."""
    from .score import score as score_tables

    table_scores = {}
    for p in sorted(tables_runs_dir.glob("*.json")):
        rec = load_run(p)
        if rec.get("provider") == "anthropic":
            table_scores[rec["model"]] = score_tables(rec)["exact"]

    rows = []
    for p in sorted(raw_dir.glob("*.json")):
        rec = load_run(p)
        stats = score_raw_run(rec)
        completed = max(timestamp(r) for r in rec["responses"].values())
        curated = table_scores.get(stats["model"])
        delta = (stats["exact"] - curated) if curated is not None else None
        rows.append(
            {
                "model": stats["model"],
                "file": p.name,
                "log": "leaderboard/raw_runs/" + p.name,
                "date": completed.astimezone(timezone.utc).date().isoformat(),
                "reasoning_effort": stats["reasoning_effort"],
                "curated_exact": curated,
                "raw_exact": stats["exact"],
                "delta": delta,
                "inputs": stats["evidence"],
                "value": stats["value_matches"],
                "cutoffs": stats["cutoffs"],
                "invalid": stats["invalid"],
                "input_tokens": stats["input_tokens"],
                "output_tokens": stats["output_tokens"],
                "exact_by_category": stats["by_type"],
                "by_ticker": stats["by_ticker"],
                "errors": stats["errors"],
            }
        )
    rows.sort(key=lambda r: (-r["raw_exact"], r["model"]))
    payload = {
        "protocol": RAW_VERSION,
        "filings": 23,
        "questions": 100,
        "max_tokens": RAW_LIMIT,
        "runs": rows,
    }

    md_lines = [
        "| Model (full-filings-v1) | Curated tables | Full SEC filings | Delta | Inputs / 98 | Value / 98 | Input tokens |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in rows:
        cur = f"{r['curated_exact']}/100" if r["curated_exact"] is not None else "—"
        if r["delta"] is None:
            dlt = "—"
        elif r["delta"] == 0:
            dlt = "0"
        else:
            dlt = f"{r['delta']:+d}"
        eff = (
            "reasoning off"
            if r["reasoning_effort"] == "none"
            else f"{r['reasoning_effort']} reasoning"
        )
        md_lines.append(
            f"| [{r['model']}]({r['log']}) ({eff}) | {cur} | **{r['raw_exact']}/100** | "
            f"{dlt} | {r['inputs']} | {r['value']} | {r['input_tokens']:,} |"
        )
    md_table = "\n".join(md_lines)

    html_doc = render_raw_html(payload)
    out = {
        REPO / "docs/full-filings.json": json.dumps(payload, indent=2) + "\n",
        REPO / "docs/full-filings.html": html_doc,
    }
    readme_path = REPO / "README.md"
    readme_text = readme_path.read_text(encoding="utf-8")
    if RAW_START in readme_text and RAW_END in readme_text:
        pre = readme_text.split(RAW_START)[0]
        post = readme_text.split(RAW_END)[1]
        out[readme_path] = pre + RAW_START + "\n" + md_table + "\n" + RAW_END + post
    return out


def render_raw_html(payload):
    """Render a clean static comparison page for curated tables vs full SEC filings."""
    rows_html = []
    for r in payload["runs"]:
        cur = f"{r['curated_exact']}/100" if r["curated_exact"] is not None else "—"
        if r["delta"] is None:
            dlt, dlt_cls = "—", "num"
        elif r["delta"] < 0:
            dlt, dlt_cls = f"{r['delta']:+d}", "num delta-neg"
        elif r["delta"] > 0:
            dlt, dlt_cls = f"{r['delta']:+d}", "num strong"
        else:
            dlt, dlt_cls = "0", "num"
        eff = (
            "thinking off"
            if r["reasoning_effort"] == "none"
            else f"{r['reasoning_effort']} reasoning"
        )
        rows_html.append(
            "<tr>"
            f'<td><a href="https://github.com/Bortlesboat/sec-filing-checks/blob/main/{r["log"]}">'
            f"{r['model']}</a><small>Anthropic · {eff}</small></td>"
            f'<td class="num">{cur}</td>'
            f'<td class="num strong">{r["raw_exact"]}/100</td>'
            f'<td class="{dlt_cls}">{dlt}</td>'
            f'<td class="num">{r["inputs"]}/98</td>'
            f'<td class="num">{r["value"]}/98</td>'
            f'<td class="num">{r["cutoffs"]}/2</td>'
            f'<td class="num">{r["invalid"]}</td>'
            f'<td class="num">{r["input_tokens"]:,}</td>'
            "</tr>"
        )
    table_body = "\n".join(rows_html)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>Full SEC Filings Track · SEC Filing Checks</title>
<style>
:root{{--ink:#192b33;--rule:#d2d9d7;--dim:#54666f;--green:#087454;--miss:#9f3e23;--serif:Georgia,"Iowan Old Style",serif}}
@media(prefers-color-scheme:dark){{:root{{--ink:#e9eeee;--rule:#394644;--dim:#afbfbe;--green:#68d1ad;--miss:#ffb293}}}}
*{{box-sizing:border-box}}
body{{margin:0;color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}}
main{{width:min(1040px,94%);margin:0 auto;padding:28px 0 48px}}
header{{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;padding-bottom:16px;border-bottom:1px solid var(--rule);font-size:14px}}
a{{color:inherit;text-underline-offset:4px}}
a:hover{{color:var(--green)}}
h1{{font:500 clamp(28px,4.5vw,44px)/1.1 var(--serif);margin:24px 0 10px;letter-spacing:-.03em}}
h2{{font:500 20px/1.2 var(--serif);margin:26px 0 8px;letter-spacing:-.02em}}
p.lede{{color:var(--dim);max-width:78ch;margin:0 0 22px}}
ul.notes{{color:var(--dim);max-width:78ch;padding-left:18px;margin:8px 0 0}}
ul.notes li{{margin:6px 0}}
.scroll{{overflow-x:auto}}
table{{width:100%;border-collapse:collapse;font-size:14px}}
th,td{{padding:11px 10px;border-bottom:1px solid var(--rule);text-align:left;white-space:nowrap}}
th:first-child,td:first-child{{padding-left:0}}
th{{font-size:12px;color:var(--dim);font-weight:600}}
td small{{display:block;font-size:12px;color:var(--dim)}}
.num{{text-align:right}}
.strong{{font-weight:700;color:var(--green)}}
.delta-neg{{color:var(--miss);font-weight:600}}
footer{{margin-top:28px;padding-top:14px;border-top:1px solid var(--rule);display:flex;flex-wrap:wrap;gap:16px;font-size:13px;color:var(--dim)}}
</style>
</head>
<body>
<main>
<header>
  <strong>SEC Filing Checks · Full SEC Filings (full-filings-v1)</strong>
  <div><a href="./">← Curated tables</a> · <a href="fpa-cross-filing.html">Cross-filing FP&amp;A</a> · <a href="full-filings.json">JSON</a> · <a href="https://github.com/Bortlesboat/sec-filing-checks">GitHub ↗</a></div>
</header>
<h1>Curated tables vs. complete SEC filings</h1>
<p class="lede">Each model answered the same 100 deterministic SEC Filing Checks questions, receiving the complete plain-text conversion of all 23 SEC 10-K, 10-Q, and 8-K filings from cover page to signatures (~2.73M input tokens per model, no search, no calculator).</p>
<div class="scroll">
<table>
<thead>
<tr><th>Model / response log</th><th class="num">Curated tables</th><th class="num">Full SEC filings</th><th class="num">Delta</th><th class="num">Inputs</th><th class="num">Value</th><th class="num">Cutoffs</th><th class="num">Invalid</th><th class="num">Input tokens</th></tr>
</thead>
<tbody>
{table_body}
</tbody>
</table>
</div>
<h2>Key observations</h2>
<ul class="notes">
  <li><strong>Opus 5.5 vs. Opus 5.6 long-context separation:</strong> Both scored 100/100 on curated tables, but on complete raw filings Claude Opus 5.5 dropped to 95/100 (−5)—missing three margin calculations on long 10-Ks (<code>avgo_margin</code>, <code>coin_margin</code>, <code>hood_margin</code>), <code>mstr_basic</code> basis, and <code>adbe_shares</code>—while Opus 5.6 held 99/100.</li>
  <li><strong>Adobe diluted shares (<code>adbe_shares</code>):</strong> Both Claude Opus 5.6 and Claude Sonnet 5.6 scored 99/100 on complete filings and missed only <code>adbe_shares</code>. On the face of Adobe's FY2024 Consolidated Statements of Income, diluted shares are rounded to whole millions (459 → 450, −1.96%). Reading the entire 10-K, both models located Note 15 (Net Income Per Share), which reports one decimal place (459.1 → 449.7, −2.05%).</li>
  <li><strong>Strategy share basis (<code>mstr_basic</code>):</strong> Claude Sonnet 5.6 fixed its sole curated-table miss (<code>mstr_basic</code> basis label) when given the complete Strategy 10-K, offsetting the Adobe Note 15 divergence for 99/100 on both tracks.</li>
  <li><strong>Strict JSON compliance (<code>claude-sonnet-5-5</code>):</strong> All 23 completions finished cleanly (<code>finish: stop</code>) and included JSON answers, but prepended visible prose scratchpad before the JSON object. Because the protocol requires a single JSON object without prose, the strict decoder marks all 100 answers invalid.</li>
</ul>
<footer>
  <span>Protocol: {payload["protocol"]} · {payload["filings"]} filings · {payload["questions"]} questions · max_tokens={payload["max_tokens"]}</span>
  <a href="https://github.com/Bortlesboat/sec-filing-checks/blob/main/SOURCES.md">SEC sources ↗</a>
</footer>
</main>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    run_p = sub.add_parser("run", help="run one Anthropic model across all 23 complete SEC filings")
    run_p.add_argument("--model", required=True)
    run_p.add_argument("--out", type=Path, required=True)
    run_p.add_argument("--confirm-paid-api", action="store_true")
    run_p.add_argument("--resume", action="store_true")

    score_p = sub.add_parser("score", help="score a full-filings-v1 run JSON")
    score_p.add_argument("run", type=Path)

    build_p = sub.add_parser("build", help="rebuild full-filings HTML, JSON, and README section")
    build_p.add_argument("--check", action="store_true")

    args = parser.parse_args()
    if args.cmd == "run":
        collect_raw(
            args.model,
            args.out,
            confirmation="paid-api" if args.confirm_paid_api else None,
            resume=args.resume,
        )
    elif args.cmd == "score":
        print(json.dumps(score_raw_run(load_run(args.run)), indent=2))
    elif args.cmd == "build":
        artifacts = build_raw_artifacts()
        for path, content in artifacts.items():
            if args.check:
                if not path.is_file() or path.read_text(encoding="utf-8") != content:
                    parser.error(f"Stale {path.name}. Run python -m leaderboard.full_filings build")
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
