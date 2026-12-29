# SEC Filing Checks

**100 regression tests for AI agents that read SEC filings.** Check the filing, dates, units, source numbers and arithmetic. Run the grader offline with Python 3.10+ and no API key.

## [Model leaderboard](https://bortlesboat.github.io/sec-filing-checks/)

One request per filing. Each model gets the same selected rows and questions, without web search or a calculator. Exact answers must include the correct source data and calculation. An invalid response earns no credit for the affected questions.

<!-- scores:start -->
| Model and responses | Served by | Exact / 100 | Inputs / 98 | Value / 98 | Cutoffs / 2 | Invalid |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [claude-opus-5-5](leaderboard/runs/anthropic-claude-opus-5-5.json) | Anthropic · low reasoning | **100** | 98 | 98 | 2 | 0 |
| [claude-opus-5-6](leaderboard/runs/anthropic-claude-opus-5-6.json) | Anthropic · low reasoning | **100** | 98 | 98 | 2 | 0 |
| [claude-sonnet-5-6](leaderboard/runs/anthropic-claude-sonnet-5-6.json) | Anthropic · low reasoning | **99** | 97 | 98 | 2 | 0 |
| [claude-opus-5](leaderboard/runs/anthropic-claude-opus-5.json) | Anthropic | **74** | 93 | 72 | 2 | 5 |
| [claude-opus-4-5-20251101](leaderboard/runs/anthropic-claude-opus-4-5-20251101.json) | Anthropic | **73** | 98 | 71 | 2 | 0 |
| [claude-opus-4-6](leaderboard/runs/anthropic-claude-opus-4-6.json) | Anthropic | **66** | 94 | 67 | 2 | 0 |
| [Qwen/Qwen4-35B-A3B](leaderboard/runs/host-horde.json) | AI Horde | **62** | 84 | 61 | 2 | 13 |
| [Qwen/Qwen3.8-Flash-Next](leaderboard/runs/host-flash.json) | AI Horde | **52** | 66 | 51 | 1 | 32 |
| [claude-sonnet-4-6](leaderboard/runs/anthropic-claude-sonnet-4-6.json) | Anthropic | **37** | 60 | 40 | 0 | 35 |
| [claude-opus-4-7](leaderboard/runs/anthropic-claude-opus-4-7.json) | Anthropic | **32** | 39 | 52 | 2 | 30 |
| [claude-haiku-5-5](leaderboard/runs/anthropic-claude-haiku-5-5.json) | Anthropic | **27** | 32 | 57 | 2 | 1 |
| [claude-haiku-4-5-20251001](leaderboard/runs/anthropic-claude-haiku-4-5-20251001.json) | Anthropic | **26** | 26 | 52 | 2 | 0 |
| [claude-opus-4-8](leaderboard/runs/anthropic-claude-opus-4-8.json) | Anthropic | **25** | 29 | 68 | 1 | 10 |
| [nvidia/nemotron-3.5-super-vl:free](leaderboard/runs/or-nvidia-nemotron-3-5-super-vl.json) | OpenRouter | **21** | 27 | 65 | 0 | 1 |
| [claude-sonnet-5](leaderboard/runs/anthropic-claude-sonnet-5.json) | Anthropic | **9** | 9 | 21 | 0 | 72 |
| [nvidia/nemotron-3.5-lightning:free](leaderboard/runs/or-nvidia-nemotron-3-5-lightning.json) | OpenRouter | **6** | 8 | 25 | 0 | 28 |
| [qwen3.5:4b](leaderboard/runs/qwen35-4b.json) | Ollama 0.40.5 / nvfp4 | **3** | 2 | 16 | 1 | 36 |
| [nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free](leaderboard/runs/or-nvidia-nemotron-3-nano-omni-30b-a3b-reasoning.json) | OpenRouter | **2** | 3 | 14 | 0 | 46 |
| [claude-sonnet-5-5](leaderboard/runs/anthropic-claude-sonnet-5-5.json) | Anthropic · low reasoning | **0** | 0 | 0 | 0 | 100 |
| [qwen3:8b](leaderboard/runs/qwen3-8b.json) | Ollama 0.40.5 / Q4_K_M | **0** | 4 | 20 | 0 | 10 |
| [recursive/flint-v1.1:free](leaderboard/runs/or-recursive-flint-v1-1.json) | OpenRouter · required reasoning<br>Empty at token limit on 23/23 filings | **0** | 0 | 0 | 0 | 100 |
<!-- scores:end -->

Inputs and final values are scored separately on the 98 numeric questions. The other two questions test when to decline an answer. Each row represents one run. Hosted names are reported by their providers.

[Try a filing in a chat](https://bortlesboat.github.io/sec-filing-checks/#all/nvda_revenue) · [Download scores (JSON)](https://bortlesboat.github.io/sec-filing-checks/results.json) · [Method and reproduction](leaderboard/README.md)

**[Run a model](CONTRIBUTING.md#submit-a-model-run)** · [Pick a first issue](https://github.com/Bortlesboat/sec-filing-checks/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22) · [Compare provider options](leaderboard/README.md#account-based-providers)

One submission covers all 100 questions in 23 prompts. Use a volunteer AI Horde worker without an API key, run local Ollama weights, or bring your own eligible provider account. Independent reruns appear alongside the original score.

## [Curated tables vs. complete SEC filings](https://bortlesboat.github.io/sec-filing-checks/full-filings.html)

The main leaderboard tests normalization and arithmetic on curated excerpts (`filing-tables-v1`). The [`full-filings-v1`](https://bortlesboat.github.io/sec-filing-checks/full-filings.html) track grades the exact same 100 questions when models read all 23 complete plain-text SEC filings from cover page to signatures (~2.73M input tokens per model, no search, no calculator).

<!-- raw-scores:start -->
| Model (full-filings-v1) | Curated tables | Full SEC filings | Delta | Inputs / 98 | Value / 98 | Input tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [claude-opus-5-6](leaderboard/raw_runs/anthropic-claude-opus-5-6.json) (low reasoning) | 100/100 | **99/100** | -1 | 97 | 97 | 2,732,966 |
| [claude-sonnet-5-6](leaderboard/raw_runs/anthropic-claude-sonnet-5-6.json) (low reasoning) | 99/100 | **99/100** | 0 | 97 | 97 | 2,732,966 |
| [claude-opus-5-5](leaderboard/raw_runs/anthropic-claude-opus-5-5.json) (low reasoning) | 100/100 | **95/100** | -5 | 96 | 94 | 2,732,966 |
| [claude-haiku-5-5](leaderboard/raw_runs/anthropic-claude-haiku-5-5.json) (reasoning off) | 27/100 | **27/100** | 0 | 29 | 59 | 2,732,943 |
| [claude-sonnet-5-5](leaderboard/raw_runs/anthropic-claude-sonnet-5-5.json) (low reasoning) | 0/100 | **0/100** | 0 | 0 | 0 | 2,732,966 |
<!-- raw-scores:end -->

[Inspect the full-filings comparison](https://bortlesboat.github.io/sec-filing-checks/full-filings.html) · [Download full-filings scores (JSON)](https://bortlesboat.github.io/sec-filing-checks/full-filings.json) · [Raw run logs](leaderboard/raw_runs)

## [Cross-filing FP&A reconciliations](https://bortlesboat.github.io/sec-filing-checks/fpa-cross-filing.html)

Single-filing checks saturate at 99–100/100 on Opus 5.6 and Sonnet 5.6. The [`fpa-cross-filing-v1`](https://bortlesboat.github.io/sec-filing-checks/fpa-cross-filing.html) track grades **50 deterministic multi-filing FP&A checks** across 10 mega-cap issuers (NVDA, MSFT, AMZN, GOOG, META, TSLA, AMD, CRM, ADBE, WMT): each prompt supplies **both** the complete companion Q3 Form 10-Q and full-year Form 10-K (~150K–280K tokens per request, ~1.9M input tokens per run) and tests standalone Q4 revenue/margin/CapEx back-outs (`FY − 9M`), SBC-adjusted FCF margins, and ASC 842 operating-lease imputed interest footnotes.

<!-- fpa-scores:start -->
| Model & effort (`fpa-cross-filing-v1`) | Exact / 50 | Inputs / 50 | Value / 50 | Invalid | Q4 Rev | Q4 Margin | Q4 CapEx | SBC FCF | Leases | Est. cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [claude-sonnet-5-6](leaderboard/fpa_runs/anthropic-claude-sonnet-5-6-low.json) (low reasoning) | **50/50** | 50 | 50 | 0 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | $3.83 |
| [claude-sonnet-5-6](leaderboard/fpa_runs/anthropic-claude-sonnet-5-6-medium.json) (medium reasoning) | **50/50** | 50 | 50 | 0 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | $3.84 |
| [claude-opus-5-6](leaderboard/fpa_runs/anthropic-claude-opus-5-6-low.json) (low reasoning) | **50/50** | 50 | 50 | 0 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | $7.64 |
| [claude-opus-5-6](leaderboard/fpa_runs/anthropic-claude-opus-5-6-high.json) (high reasoning) | **50/50** | 50 | 50 | 0 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | $7.66 |
| [claude-opus-5-5](leaderboard/fpa_runs/anthropic-claude-opus-5-5-low.json) (low reasoning) | **49/50** | 50 | 49 | 0 | 10/10 | 9/10 | 10/10 | 10/10 | 10/10 | $7.67 |
| [claude-haiku-5-5](leaderboard/fpa_runs/anthropic-claude-haiku-5-5-none.json) (thinking off) | **3/50** | 9 | 5 | 25 | 0/10 | 0/10 | 0/10 | 0/10 | 3/10 | $0.19 |
<!-- fpa-scores:end -->

[Inspect the cross-filing FP&A leaderboard](https://bortlesboat.github.io/sec-filing-checks/fpa-cross-filing.html) · [Download FP&A scores (JSON)](https://bortlesboat.github.io/sec-filing-checks/fpa-cross-filing.json) · [FP&A run logs](leaderboard/fpa_runs)

## Right headline number, wrong inputs

NVIDIA grew annual revenue from **$60,922M** to **$130,497M** in FY2025 (**+114.20%**).

| [NVDA FY2025 10-K](https://www.sec.gov/Archives/edgar/data/1045810/000104581025000023/nvda-20250126.htm) | Jan 28, 2024 | Jan 26, 2025 | Reported change |
| --- | ---: | ---: | ---: |
| Total revenue (table, in millions) | 60,922 | 130,497 | +114.20% |
| Total revenue (normalized, whole USD) | 60,922,000,000 | 130,497,000,000 | **+114.20%** |
| Operating income (table, in millions) | 32,972 | 81,453 | +829.59 bps margin |

In the [Nemotron 3.5 Super VL run](https://bortlesboat.github.io/sec-filing-checks/#all/nvda_revenue), the model returned the exact headline **114.20%** growth rate—but copied `60,922` and `130,497` straight from the "(in millions)" table into fields that required whole dollars. Both inputs were off by 1,000,000x, so the ratio still matched. A final-answer-only grader marks it right; `sec-filing-checks` flags `inputs.prior_revenue_usd` and `inputs.current_revenue_usd`.

The suite also checks share-count dates (cover page vs. balance sheet), intermediate EPS rounding, and filing acceptance cutoffs.

## Try it in 30 seconds

```sh
git clone https://github.com/Bortlesboat/sec-filing-checks.git
cd sec-filing-checks
python check.py compare examples/cover-page.json examples/balance-sheet.json --id purr
```

The first answer fails on `inputs.current_shares` and `value`. The corrected answer passes. Both are hand-written examples. Open [index.html](index.html) locally to explore four calculations, including the two different denominators in Strategy's BTC table.

## Test your agent

```sh
python check.py questions --ticker NVDA > questions.json
# Give the exported JSON to your agent. Save its JSON response as predictions.json.
python check.py grade predictions.json --ticker NVDA
```

The export includes instructions, required input names and links to the filing and its EDGAR index. Your agent needs its own way to read the sources. Keep the answer key and checkout outside its context. Inspect [a sample response](examples/balance-sheet.json) or run `python check.py answers --ticker NVDA` after grading.

Use the same filter at both steps. Omit all filters to grade the full set. You can pass `-` to read a response from standard input.

```sh
python check.py questions --category treasury
python check.py questions --id aapl
python check.py compare before.json after.json
```

`grade` returns 0 when every selected answer matches and 1 for differences, missing cases or extra IDs. `compare` reports fixes and regressions by ID. It returns 1 for any newly failing case or unexpected ID, even if the overall score improved. Invalid files, duplicate keys and empty selections return 2.

## What's covered

| Filter | Questions | Example |
| --- | ---: | --- |
| `statements` | 80 | Five questions each for 16 public issuers (NVDA, MSFT, GOOG, META, AMZN, TSLA, WMT, COST, and more) on revenue, operating margins, diluted shares, EPS, and a company-specific line item. |
| `per_share` | 6 | Calculate Apple's EPS change before intermediate rounding, separate basic vs. diluted share bases, and reconcile cover-page vs. balance-sheet dates. |
| `treasury` | 14 | Reconcile balance-sheet digital-asset holdings, purchases, fair-value marks, receivables, and pledged collateral. |

Two questions require `{"status":"unavailable"}` because the linked filing had not yet been accepted at the cutoff. The [source guide](SOURCES.md) links all 23 filings across 22 issuers, explains each calculation and lists the common traps.

These are public regression cases. They can catch a change in a parser, prompt or model. Passing cannot establish independent retrieval or generalization to unseen filings.

## Integrate

### Python

```python
import json
from pathlib import Path
from sec_filing_checks import questions, select, parse_predictions, report

cases = select(ticker="PURR", case_id="purr")
print(json.dumps(questions(cases), indent=2))
response = Path("examples/balance-sheet.json").read_text(encoding="utf-8")
print(report(parse_predictions(response), cases))
```

### GitHub Actions

After your workflow writes the answers to `predictions.json`, add this step on a runner with Python 3.10 or later.

```yaml
- uses: Bortlesboat/sec-filing-checks@v0.1.0
  with:
    predictions: predictions.json
    ticker: NVDA
```

For all 100 questions, omit `ticker`. You can also filter by `category` or `case-id`. See the [integration tests](.github/workflows/test.yml).

### MCP

Install the optional server with `python -m pip install ".[mcp]"` from the checkout. Configure your client to start the installed command over stdio.

```json
{
  "mcpServers": {
    "sec-filing-checks": {
      "command": "sec-filing-checks",
      "args": ["mcp"]
    }
  }
}
```

`list_cases` accepts an optional ticker and category. `get_question` takes a case ID and returns a prompt with source links. Neither tool exposes answers. Grade the output separately.

## Related SEC filing datasets

For primary-source-linked executive leadership, boards of directors, CEO compensation, say-on-pay votes, director elections and board interlocks across all 500 S&P 500 companies, see [ExecScout](https://execscout.org), its CC BY 4.0 repository [execscout-data](https://github.com/Bortlesboat/execscout-data), and its free read-only MCP server (`https://execscout.org/mcp`).

## Contribute

Submit a [model run or replication](CONTRIBUTING.md#submit-a-model-run) and a short explanation of one answer. Every score is useful, including a zero.

Bring [one filing that breaks a plausible calculation](CONTRIBUTING.md). Include a source reconciliation and a test that fails for the tempting wrong answer. Run `python -m unittest -v` to check the suite. The MCP test runs when the extra is installed.

[MIT license](LICENSE)
