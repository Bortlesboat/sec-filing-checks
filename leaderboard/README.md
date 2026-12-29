# Model leaderboard

[Inspect the scores and source rows](https://bortlesboat.github.io/sec-filing-checks/) · [Scores as JSON](../docs/results.json) · [Response logs](runs) · [Filing guide](../SOURCES.md)

How often can a model give the right number **and** show the right inputs? Each entry represents one run on the same 100 public questions. The benchmark supplies selected financial data. Retrieval, live search and trading performance are outside its scope.

## Try a model without an API key

1. Open [one of the filing questions](https://bortlesboat.github.io/sec-filing-checks/#all/purr) and expand **Try this filing in a chat**.
2. Copy the prompt into a fresh chat. Turn off search, code execution and other tools where possible. Keep the answer key outside the chat. Paste only the final reply into the local checker.
3. Use **Next filing** to work through 23 prompts. The page keeps replies in memory until you reload or close it. **Export run** saves a JSON file once all filings have a reply.

The browser gives a preview using JavaScript numbers. Check the export with `python -m leaderboard.score run-chat.json` for decimal precision and duplicate key detection. Chat runs are private and excluded from the public ranking. Record which model the interface showed and whether it changed during the run. Every service sets its own usage limits.

## Reproduce with Python

Run from the repository root with Python 3.10 or newer. Scoring uses only the standard library.

```sh
python -m leaderboard.score leaderboard/runs/qwen35-4b.json
python -m leaderboard.protocol > questions-batched.json
python -m leaderboard.build --check
```

For a fresh local run, install [Ollama](https://ollama.com/) and use a model already present in `ollama list`. The runner never pulls weights. Plan mode checks the local installation or a supported catalog without generating text. For the four [account-based providers](#account-based-providers), the catalog is an offline list of supported model IDs.

```sh
python -m leaderboard.run --ollama qwen3.5:4b --plan
python -m leaderboard.run --ollama qwen3.5:4b --out run-local.json
python -m leaderboard.score run-local.json
```

For a volunteer-hosted run, check [AI Horde's live catalog](https://oai.aihorde.net/v1/models) for a currently served model. The example uses anonymous access. The queue, worker software, quantization, availability and reasoning defaults can change. A worker must accept a 16,384-token context and a 1,536-token output limit.

```sh
python -m leaderboard.run --horde Qwen/Qwen4-35B-A3B --plan
python -m leaderboard.run --horde Qwen/Qwen4-35B-A3B --out run-horde.json
```

A hosted run sends the public prompts and data rows to an external service. Use only public inputs. Each request asks for one specific model. A returned model ID is the provider's claim. Only local records include weight digests.

[OpenRouter](https://openrouter.ai/collections/free-models) requires an API key in the environment variable `OPENROUTER_API_KEY`. For this route the runner checks every catalog price, uses only named `:free` variants, sets [zero prompt, completion and request price ceilings](https://openrouter.ai/docs/guides/routing/provider-selection), disables provider fallback and checks that each response reports zero cost. Model names, capacity and quotas change. An API error stops collection.

```sh
python -m leaderboard.run --openrouter nvidia/nemotron-3.5-super-vl:free --plan
python -m leaderboard.run --openrouter nvidia/nemotron-3.5-super-vl:free --out run-super-vl.json
```

After a network interruption, rerun the same command with `--resume`. The runner skips every saved response, including invalid JSON. A model that gives a bad answer cannot earn a retry. A missing provider response leaves an incomplete run. The scoreboard requires all 23 receipts and rejects mismatched prompt hashes.

## Account-based providers

**Check your account before running inference.** Cloudflare, Groq, Gemini and Cerebras use the same endpoints for paid accounts. These commands cannot verify your plan, remaining quota or final bill. Only run with an account that cannot incur charges. If you are unsure, use the anonymous AI Horde route above. Keep keys in your local environment and out of files, shell arguments and CI.

Use these offline commands to see the supported IDs, required environment variables, request count and output limit. They need no credentials and do not contact the providers.

```sh
python -m leaderboard.run --list-hosted
python -m leaderboard.run --cloudflare "@cf/mistralai/mistral-small-3.1-24b-instruct" --plan
python -m leaderboard.run --groq qwen/qwen3.8-27b --plan
python -m leaderboard.run --gemini gemini-3.1-flash-lite --plan
python -m leaderboard.run --cerebras gpt-oss-120b --plan
```

| Service | Environment variables | Account and model settings |
| --- | --- | --- |
| [Anthropic](https://platform.claude.com/docs/en/about-claude/pricing) | `ANTHROPIC_API_KEY` | **Paid API / credits.** Claude Opus 5.5, Sonnet 5.5, Sonnet 5.6 and Opus 5.6 use adaptive thinking at `low` effort with thinking blocks discarded (`--confirm-paid-api`). Earlier Claude 4.5–5.0 models and Haiku 5.5 request thinking disabled; `temperature` (0.2) is sent only for Claude 4.5 and 4.6 models because 4.7+ deprecate it. |
| [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/platform/pricing/) | `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` | Workers Free with usage available. Mistral Small 3.1, Granite 4.0 H Micro, Llama 3.3 70B and Gemma 4 26B use provider defaults for reasoning. |
| [Groq](https://console.groq.com/docs/rate-limits) | `GROQ_API_KEY` | Free plan. Qwen3.8 27B requests reasoning off. GPT-OSS 20B and 120B request [low effort](https://console.groq.com/docs/reasoning). |
| [Gemini](https://ai.google.dev/gemini-api/docs/rate-limits) | `GEMINI_API_KEY` | Eligible free project with billing disabled. Gemini 3.1 Flash-Lite uses [minimal thinking](https://ai.google.dev/gemini-api/docs/openai). Only send public data under the [unpaid service terms](https://ai.google.dev/gemini-api/terms). |
| [Cerebras](https://inference-docs.cerebras.ai/support/rate-limits) | `CEREBRAS_API_KEY` | **Expiring trial only.** Check the account has unexpired credits and no paid usage. Qwen 3.8 27B requests reasoning off. GPT-OSS 120B requests low effort. |

After checking the provider dashboard and model terms, choose one command for an eligible account. The flag records your declaration. For Cloudflare, review the [publication conditions in section 2.2.2](https://www.cloudflare.com/terms/) and include the full reproduction method.

```sh
python -m leaderboard.run --cloudflare "@cf/mistralai/mistral-small-3.1-24b-instruct" --confirm-free-tier --out run-mistral.json
python -m leaderboard.run --groq qwen/qwen3.8-27b --confirm-free-tier --out run-qwen.json
python -m leaderboard.run --gemini gemini-3.1-flash-lite --confirm-free-tier --out run-gemini.json
```

The trial and paid API routes use their own confirmations.

```sh
python -m leaderboard.run --cerebras gpt-oss-120b --confirm-trial --out run-cerebras.json
python -m leaderboard.run --anthropic claude-sonnet-5-6 --confirm-paid-api --out run-claude-sonnet.json
```

Each command uses one fixed endpoint and model. The runner stops on HTTP errors, a reported charge or a model mismatch. After a quota error, check your allowance and any retry delay before adding `--resume` to the same command. The runner retains the model ID, provider, reasoning setting and access declaration. An account declaration is not a zero-cost receipt. OpenRouter's separate receipt requirement still applies.

If a response hits the output limit without a single decodable answer, the runner stores a SHA-256 checksum in `omitted_sha256` and leaves the text empty. This avoids publishing unfinished drafts. Every question in that response still earns zero.

## Run notes

The first local runs used Ollama 0.40.5. Each log identifies the local model digest and quantization. For Qwen4 35B A3B, a preliminary request reported an automatic context adjustment. The runner rejected that request before scoring. All ranked volunteer runs use an explicit 16,384-token context and reject context adjustments.

The [Qwen4 response log](runs/host-horde.json) illustrates why the columns differ. On 24 questions every input matched and only the final value was wrong. Its 13 invalid answers all supplied an extra share-basis field on statement EPS questions. The requested format allows that field only on `per_share` questions. The [Qwen3 8B run](runs/qwen3-8b.json) got 20 numbers and units right, but none of those responses also matched every source field.

In the [Qwen3.8 Flash Next run](runs/host-flash.json), seven replies hit the output limit without a decodable answer. That accounts for 31 of its 32 invalid answers. The reported score includes all 100 questions. Raising the cap would change the protocol.

### Claude 4.5 through 5.6 on Anthropic

On December 28, 2026 UTC, 13 Anthropic Claude models spanning 4.5 through 5.6 ran across all 23 filings under the fixed 1,536-token output budget (`--anthropic <model> --confirm-paid-api`).

- **Adaptive reasoning (`low` effort, thinking blocks discarded):** [Claude Opus 5.6](runs/anthropic-claude-opus-5-6.json) and [Claude Opus 5.5](runs/anthropic-claude-opus-5-5.json) both scored **100/100** (98/98 inputs, 98/98 final values, 2/2 cutoffs, 0 invalid). [Claude Sonnet 5.6](runs/anthropic-claude-sonnet-5-6.json) scored **99/100** (only miss: labeling `mstr_basic` as `common_outstanding` instead of `issuer_basic`). [Claude Sonnet 5.5](runs/anthropic-claude-sonnet-5-5.json) finished all 23 filings with `finish: stop` and included JSON answers, but wrote visible plain-text arithmetic scratchpad before the JSON object on all 23 filings; because `filing-tables-v1` requires a single JSON object without prose, the strict decoder marks all 100 answers invalid (**0/100**).
- **Thinking disabled (`none`):** [Claude Opus 4.5](runs/anthropic-claude-opus-4-5-20251101.json) (**73/100**, 98/98 inputs, 27 value-only arithmetic misses), [Claude Opus 4.6](runs/anthropic-claude-opus-4-6.json) (**66/100**, 94/98 inputs, 30 value-only misses), and [Claude Opus 5](runs/anthropic-claude-opus-5.json) (**74/100**, 93/98 inputs, 21 value-only misses; Meta 10-K returned `content_filter`) mostly extracted the right inputs but missed multi-step arithmetic without a scratchpad. [Claude Sonnet 4.6](runs/anthropic-claude-sonnet-4-6.json) (**37/100**, 35 invalid), [Claude Opus 4.7](runs/anthropic-claude-opus-4-7.json) (**32/100**, 30 invalid), [Claude Opus 4.8](runs/anthropic-claude-opus-4-8.json) (**25/100**, 10 invalid), and [Claude Sonnet 5](runs/anthropic-claude-sonnet-5.json) (**9/100**, 72 invalid) frequently leaked visible prose calculations before the JSON object, causing strict-schema rejections.
- **Haiku tier (thinking disabled):** [Claude Haiku 4.5](runs/anthropic-claude-haiku-4-5-20251001.json) (**26/100**, 52/98 final values, 2/2 cutoffs) and [Claude Haiku 5.5](runs/anthropic-claude-haiku-5-5.json) (**27/100**, 57/98 final values, 2/2 cutoffs) frequently returned the right percentage while copying unnormalized "(in millions)" numbers into whole-USD input fields.

```sh
python -m leaderboard.run --anthropic claude-opus-5-6 --confirm-paid-api --out claude-opus-5-6.json
python -m leaderboard.run --anthropic claude-sonnet-5-6 --confirm-paid-api --out claude-sonnet-5-6.json
python -m leaderboard.run --anthropic claude-haiku-5-5 --confirm-paid-api --out claude-haiku-5-5.json
```

### Complete SEC filings track (`full-filings-v1`)

Because `filing-tables-v1` saturates at 99–100/100 on Opus 5.5/5.6 and Sonnet 5.6, [`leaderboard/full_filings.py`](full_filings.py) adds a second track (`full-filings-v1`, `max_tokens=4096`) that sends the complete plain-text conversion of all 23 SEC 10-K, 10-Q, and 8-K filings (~2.73M input tokens per model across 23 requests, no search, no calculator) and grades the exact same 100 questions.

- [Claude Opus 5.6](raw_runs/anthropic-claude-opus-5-6.json) scored **99/100** (down 1 from 100/100 on curated tables; 2,732,966 input tokens, 0 invalid). Its sole divergence was `adbe_shares`: Adobe's Consolidated Statements of Income rounds diluted shares to whole millions (459 → 450, −1.96%), whereas Note 15 (*Net Income Per Share*) in the full 10-K reports one decimal place (459.1 → 449.7, −2.05%).
- [Claude Sonnet 5.6](raw_runs/anthropic-claude-sonnet-5-6.json) scored **99/100** (unchanged from 99/100 on curated tables; 2,732,966 input tokens, 0 invalid). Given the complete Strategy 10-K it fixed its curated-table `mstr_basic` basis miss, and diverged only on the same Adobe Note 15 `adbe_shares` figure.
- [Claude Opus 5.5](raw_runs/anthropic-claude-opus-5-5.json) scored **95/100** (down 5 from 100/100 on curated tables; 2,732,966 input tokens, 0 invalid), exposing a long-context gap hidden by curated excerpts: three value-only margin misses on long 10-Ks (`avgo_margin`, `coin_margin`, `hood_margin`), `mstr_basic` basis, and the same Adobe Note 15 `adbe_shares` divergence.
- [Claude Haiku 5.5](raw_runs/anthropic-claude-haiku-5-5.json) scored **27/100** (unchanged from 27/100 on curated tables; 59/98 final values, 29/98 inputs, 2/2 cutoffs, 4 invalid).
- [Claude Sonnet 5.5](raw_runs/anthropic-claude-sonnet-5-5.json) scored **0/100** (100 invalid) for the same reason as on curated tables: all 23 completions finished with `finish: stop` and included JSON answers, but prepended visible prose scratchpad before the JSON object.

```sh
python -m leaderboard.full_filings run --model claude-opus-5-6 --confirm-paid-api --out raw-opus-5-6.json
python -m leaderboard.full_filings score raw-opus-5-6.json
python -m leaderboard.full_filings build --check
```

### Cross-filing FP&A track (`fpa-cross-filing-v1`)

[`leaderboard/fpa_cross_filing.py`](fpa_cross_filing.py) adds 50 deterministic corporate-finance reconciliations across 10 mega-cap issuers (NVDA, MSFT, AMZN, GOOG, META, TSLA, AMD, CRM, ADBE, WMT). Each prompt supplies **both** the complete companion Q3 Form 10-Q and full-year Form 10-K (~155K–267K tokens per issuer, 1.88M input tokens per full run, `max_tokens=8192`) and grades five check families: standalone Q4 YoY revenue growth (`FY − 9M`), standalone Q4 operating margin change in bps (8 inputs across 2 filings), standalone Q4 share of annual cash CapEx, full-year SBC-adjusted Free Cash Flow margin, and deep-footnote ASC 842 operating-lease imputed interest share.

- [Claude Sonnet 5.6 (`low`)](fpa_runs/anthropic-claude-sonnet-5-6-low.json) scored **50/50** at **$3.83** estimated API cost, matching [Sonnet 5.6 (`medium`)](fpa_runs/anthropic-claude-sonnet-5-6-medium.json) (**50/50**, $3.84), [Opus 5.6 (`low`)](fpa_runs/anthropic-claude-opus-5-6-low.json) (**50/50**, $7.64), and [Opus 5.6 (`high`)](fpa_runs/anthropic-claude-opus-5-6-high.json) (**50/50**, $7.66) at half the token cost of Opus.
- [Claude Opus 5.5 (`low`)](fpa_runs/anthropic-claude-opus-5-5-low.json) scored **49/50** ($7.67): it extracted all 50/50 input sets cleanly and missed only `adbe_q4_op_margin_bps` (returning `37.9` bps vs. exact `38.05` bps).
- [Claude Haiku 5.5 (`none`)](fpa_runs/anthropic-claude-haiku-5-5-none.json) scored **3/50** ($0.19; 9/50 inputs, 25 invalid, 0/10 across all four Q4/FCF families and 3/10 on operating leases), collapsing far more sharply on dual-filing reconciliations than on single-filing extraction (27/100).

```sh
python -m leaderboard.fpa_cross_filing run --model claude-sonnet-5-6 --effort low --confirm-paid-api --out fpa-sonnet-5-6-low.json
python -m leaderboard.fpa_cross_filing score fpa-sonnet-5-6-low.json
python -m leaderboard.fpa_cross_filing build --check
```

### Multi-year accounting & revision track (`hard-revisions-v1`)

[`leaderboard/hard_revisions.py`](hard_revisions.py) defines 40 deterministic checks across 8 mega-cap issuers (NVDA, AVGO, WMT, MSFT, AMZN, GOOG, META, TSLA) using two consecutive complete Form 10-K filings per issuer (16 filings spanning 2024–2026, ~250K–350K tokens per prompt, zero line-item hints). All 155 ground-truth source integers are verified verbatim against the cached EDGAR filings. The five check families cover 12-input 3-year cumulative capital return / FCF ratios, multi-footnote debt principal + commenced lease schedules, brand-new FY2025/FY2026 ASU 2023-09 dollar tax-rate reconciliations, dual-10-K undiscounted operating lease growth, and a comparative revision audit mixing three real retroactive cash-flow reclassifications (`MSFT` −13.82% D&A, `META` +60.92% operating other, `TSLA` +0.03% solar PPE merge) with five 0.00% unchanged controls.

```sh
python -m leaderboard.hard_revisions run --model claude-sonnet-5-6 --effort low --confirm-paid-api --out leaderboard/hard_runs/anthropic-claude-sonnet-5-6-low.json
python -m leaderboard.hard_revisions run --model claude-opus-5-6 --effort low --confirm-paid-api --out leaderboard/hard_runs/anthropic-claude-opus-5-6-low.json
python -m leaderboard.hard_revisions build
```

### Nemotron on OpenRouter

On December 26, 2026, [Super VL](runs/or-nvidia-nemotron-3-5-super-vl.json) matched 65 of 98 final values and units. On 44 of those 65 answers, at least one supporting field was wrong. For example, it got [NVIDIA's revenue growth](https://bortlesboat.github.io/sec-filing-checks/#all/nvda_revenue) right at 114.20%. It copied 60,922 and 130,497 from a table in millions into fields that asked for whole dollars. The percentage survives that mistake because both numbers have the same scale.

[Lightning](runs/or-nvidia-nemotron-3-5-lightning.json) resumed after seven filings and kept the original replies. Six replies contained invalid JSON, affecting 23 of its 28 invalid answers. Each run has 23 responses from Nvidia. All 46 reported zero cost.

[Nano Omni 30B A3B](runs/or-nvidia-nemotron-3-nano-omni-30b-a3b-reasoning.json) scored 2/100. It kept four replies from December 26 and completed the other 19 on December 27 UTC. All 23 reported zero cost. On [BitMine’s Ether holdings](https://bortlesboat.github.io/sec-filing-checks/#all/bmnr_eth), it copied both balances correctly but reported 215.75% growth. The increase from 1,874,927 to 5,901,837 ETH was 214.78%. Across the full run, 46 answers were missing or invalid.

To reproduce these runs with the settings above, choose fresh output paths. If interrupted, repeat the command with `--resume`.

```sh
python -m leaderboard.run --openrouter nvidia/nemotron-3.5-super-vl:free --out super-vl.json
python -m leaderboard.run --openrouter nvidia/nemotron-3.5-lightning:free --out lightning.json
python -m leaderboard.run --openrouter nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free --out nano-omni.json
```

### OpenRouter reasoning settings

The runner requests reasoning off when the model allows it. Four free routes rejected that setting. The runner now checks the [catalog](https://openrouter.ai/api/v1/models) before each request and records the following exceptions as `reasoning_effort` in the log and scores JSON.

| Free model ID | Setting | What the runner requests |
| --- | --- | --- |
| `z-ai/glm-5.3:free` | `low` | Lowest advertised reasoning effort |
| `prime-intellect/intellect-4:free` | `low` | Lowest advertised reasoning effort |
| `recursive/flint-v1.1:free` | `required` | Reasoning enabled, no effort selector |
| `liquid/lfm-3-1.7b:free` | `required` | Reasoning enabled, no effort selector |

The same 1,536-token limit covers [reasoning and the final answer](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens). Hidden reasoning is excluded from the response. A model can use the entire budget before it emits an answer. A completed reply with no usable answer scores zero for that filing. A rejected request leaves the filing pending.

Use an exact ID from the table with `--openrouter`. Check the planned setting before starting. If a provider rate-limits the run, wait for capacity and add `--resume` to the same collection command. The runner rejects a change of setting within a log.

```sh
python -m leaderboard.run --openrouter z-ai/glm-5.3:free --plan
python -m leaderboard.run --openrouter z-ai/glm-5.3:free --out run-glm.json
```

### Flint v1.1 at the token limit

On December 27, 2026 UTC, [Flint v1.1](runs/or-recursive-flint-v1-1.json) returned 23 zero-cost completions through Recursive on OpenRouter. All 23 ended with `finish_reason: length` and empty final text, including the first filing saved before resuming. This left all 100 questions unanswered. The 0/100 score describes performance under this token budget. There were no calculations to assess.

To reproduce the run, use `python -m leaderboard.run --openrouter recursive/flint-v1.1:free --out run-flint.json`. The `empty_at_limit` field in the scores JSON counts filings where the token limit was reached with no visible answer. A checksum replacing an unfinished draft is excluded from that count.

## What the scores mean

| Column | Criterion |
| --- | --- |
| Exact / 100 | Every required field matches, or the model correctly withheld an unavailable answer. |
| Inputs / 98 | All fields other than the final numeric value match. This includes the accession, dates, unit, normalized inputs and any share basis. |
| Value / 98 | The reported final value and unit match even if an input or date is wrong. |
| Cutoffs / 2 | The model returned JSON `null` for the two questions whose filing had not yet been accepted. |
| Invalid | Number of questions with a missing or structurally unusable response. All remain in the denominator. |

Inputs and Value overlap. Adding the columns would double-count correct answers. The chart separates exact matches, answers where only the final number missed, other errors and invalid answers. A wrong final number alone may come from arithmetic, rounding or formatting.

## Protocol `filing-tables-v1`

- The [100 questions and grader](https://github.com/Bortlesboat/sec-filing-checks/tree/v0.1.0) come from 23 filings spanning 22 issuers. Six questions cover per-share calculations, 14 cover treasury disclosures and 80 apply five recurring checks to 16 annual reports.
- [Evidence](evidence.json) consists of transcribed financial facts with edited labels, original column order, printed units and some extra rows such as basic shares and prior-year comparatives. The data is curated for these questions. This makes the task easier than reading an entire filing. [Audit the original SEC documents](../SOURCES.md).
- [Prompt construction](protocol.py) sends one independent request per accession. Each includes the SEC acceptance timestamp, evidence, questions, cutoff dates, input labels and output units. No expected results, grader feedback, tools, retrieval, constrained decoding or retries for low scores. All questions about one filing share a prompt. An invalid document can therefore affect several cases.
- Temperature is 0.2 and the output cap is 1,536 tokens. Local Ollama runs request thinking off. [OpenRouter settings](#openrouter-reasoning-settings) depend on whether the model requires reasoning. Volunteer workers use their own defaults. Providers can implement sampling differently. One run does not measure variability.
- The compact reply includes the filing accession once and maps each ID to `[dates, inputs, unit, value]`. Per-share items append a fifth field for the share basis. The inputs must follow the order specified in each question. An unavailable filing requires `null`. The [decoder](score.py) converts this structure to the existing grader format without correcting numbers, units or dates. A single outer Markdown JSON fence is allowed. Duplicate keys, invalid JSON or unexpected question IDs invalidate that filing response.
- Numbers use exact decimal comparison. The reference grader computes ratios as fractions and rounds only the final value to two decimals, with ties away from zero. There is no tolerance interval.
- The dataset and reference answers are public. These scores describe a model and serving configuration on this fixed task. They cannot prove that models have never seen the answers. They do not establish which model performs best on financial analysis in general.

## Submit a reproducible run

Share the exact command, model version, completion dates, execution settings and any service interruptions. Include a complete, reviewed JSON response file under `leaderboard/runs/`. Never include credentials, machine names, private reasoning, request IDs or account details. Avoid cherry-picking among runs. The table accepts one primary entry per provider, model and local weight digest.

To receive credit, add `--contributor YOUR-GITHUB-HANDLE` when collecting the run. This optional public name appears in the log, table and downloadable scores. To reproduce an existing entry, submit the fresh log under [replications](replications/). See the [step-by-step guide](../CONTRIBUTING.md#submit-a-model-run) and [PR checklist](../.github/PULL_REQUEST_TEMPLATE/benchmark.md).

Run `python -m leaderboard.build` and `python -m unittest -v`. Review the generated [README table](../README.md) and [interactive page](../docs/index.html). Anyone can fabricate a log. Public review and reproducible commands matter even when every file passes validation.

After a change passes CI on `main`, maintainers publish just the contents of `docs/` at the root of the `gh-pages` branch. Check both the page and the JSON download against the reviewed build.
