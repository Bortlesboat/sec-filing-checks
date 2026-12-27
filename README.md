# SEC Filing Checks

**100 regression tests for AI agents that read SEC filings.** Check the filing, dates, units, source numbers and arithmetic. Run the grader offline with Python 3.10+ and no API key.

## [Model leaderboard](https://bortlesboat.github.io/sec-filing-checks/)

One request per filing. Each model gets the same selected rows and questions, without web search or a calculator. Exact answers must include the correct source data and calculation. An invalid response earns no credit for the affected questions.

<!-- scores:start -->
| Model and responses | Served by | Exact / 100 | Inputs / 98 | Value / 98 | Cutoffs / 2 | Invalid |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [Qwen/Qwen4-35B-A3B](leaderboard/runs/host-horde.json) | AI Horde | **62** | 84 | 61 | 2 | 13 |
| [Qwen/Qwen3.8-Flash-Next](leaderboard/runs/host-flash.json) | AI Horde | **52** | 66 | 51 | 1 | 32 |
| [nvidia/nemotron-3.5-super-vl:free](leaderboard/runs/or-nvidia-nemotron-3-5-super-vl.json) | OpenRouter | **21** | 27 | 65 | 0 | 1 |
| [nvidia/nemotron-3.5-lightning:free](leaderboard/runs/or-nvidia-nemotron-3-5-lightning.json) | OpenRouter | **6** | 8 | 25 | 0 | 28 |
| [qwen3.5:4b](leaderboard/runs/qwen35-4b.json) | Ollama 0.40.5 / nvfp4 | **3** | 2 | 16 | 1 | 36 |
| [nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free](leaderboard/runs/or-nvidia-nemotron-3-nano-omni-30b-a3b-reasoning.json) | OpenRouter | **2** | 3 | 14 | 0 | 46 |
| [qwen3:8b](leaderboard/runs/qwen3-8b.json) | Ollama 0.40.5 / Q4_K_M | **0** | 4 | 20 | 0 | 10 |
| [recursive/flint-v1.1:free](leaderboard/runs/or-recursive-flint-v1-1.json) | OpenRouter · required reasoning<br>Empty at token limit on 23/23 filings | **0** | 0 | 0 | 0 | 100 |
<!-- scores:end -->

Inputs and final values are scored separately on the 98 numeric questions. The other two questions test when to decline an answer. Each row represents one run. Hosted names are reported by their providers.

[Try a filing in a chat](https://bortlesboat.github.io/sec-filing-checks/#all/purr) · [Download scores (JSON)](https://bortlesboat.github.io/sec-filing-checks/results.json) · [Method and reproduction](leaderboard/README.md)

**[Run a model](CONTRIBUTING.md#submit-a-model-run)** · [Pick a first issue](https://github.com/Bortlesboat/sec-filing-checks/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22) · [Compare provider options](leaderboard/README.md#account-based-providers)

One submission covers all 100 questions in 23 prompts. Use a volunteer AI Horde worker without an API key, run local Ollama weights, or bring your own eligible provider account. Independent reruns appear alongside the original score.

## One question, three share counts

Hyperliquid Strategies added **9,248,773 HYPE** in one quarter. Did an outstanding common share represent more HYPE?

| [PURR 10-Q](https://www.sec.gov/Archives/edgar/data/2078856/000119312526450174/purr-20260930.htm) | June 30, 2026 | September 30, 2026 | Change |
| --- | ---: | ---: | ---: |
| HYPE held | 29,275,085 | 38,523,858 | +31.59% |
| Common shares outstanding | 200,550,458 | 272,478,097 | +35.87% |
| **HYPE per share** | **0.145974** | **0.141383** | **−3.14%** |

In the [Qwen4 35B A3B run](https://bortlesboat.github.io/sec-filing-checks/#all/purr), the model copied all four inputs correctly and reported a **43.08% increase**. Shares grew faster than token holdings, so HYPE per share fell.

The cover page gives a real share count, but it's from November 4. Using it for September produces **−4.73%**. The grader identifies the exact field that went wrong.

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
| `per_share` | 6 | Recreate Strategy's BTC Yield, use its basic share count separately, or calculate Apple's EPS change before rounding. |
| `treasury` | 14 | Reconcile HYPE purchases and rewards, ETH valuation, BTC receivables and SOL pledged as collateral. |
| `statements` | 80 | Five questions each for 16 issuers on revenue, margins, diluted shares, EPS and a company-specific line item. |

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

## Contribute

Submit a [model run or replication](CONTRIBUTING.md#submit-a-model-run) and a short explanation of one answer. Every score is useful, including a zero.

Bring [one filing that breaks a plausible calculation](CONTRIBUTING.md). Include a source reconciliation and a test that fails for the tempting wrong answer. Run `python -m unittest -v` to check the suite. The MCP test runs when the extra is installed.

[MIT license](LICENSE)
