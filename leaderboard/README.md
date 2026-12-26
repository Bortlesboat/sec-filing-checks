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

For a fresh local run, install [Ollama](https://ollama.com/) and use a model already present in `ollama list`. The runner never pulls weights. Plan mode checks the local installation or a provider's current catalog without generating text.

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
python -m leaderboard.run --openrouter z-ai/glm-5.3:free --plan
python -m leaderboard.run --openrouter z-ai/glm-5.3:free --out run-glm.json
```

After a network interruption, rerun the same command with `--resume`. The runner skips every saved response, including invalid JSON. A model that gives a bad answer cannot earn a retry. A missing provider response leaves an incomplete run. The scoreboard requires all 23 receipts and rejects mismatched prompt hashes.

If a response hits the output limit without a single decodable answer, the runner stores a SHA-256 checksum in `omitted_sha256` and leaves the text empty. This avoids publishing unfinished drafts. Every question in that response still earns zero.

## Run notes

The first local runs used Ollama 0.40.5. Each log identifies the local model digest and quantization. For Qwen4 35B A3B, a preliminary request reported an automatic context adjustment. The runner rejected that request before scoring. All ranked volunteer runs use an explicit 16,384-token context and reject context adjustments.

The [Qwen4 response log](runs/host-horde.json) illustrates why the columns differ. On 24 questions every input matched and only the final value was wrong. Its 13 invalid answers all supplied an extra share-basis field on statement EPS questions. The requested format allows that field only on `per_share` questions. The [Qwen3 8B run](runs/qwen3-8b.json) got 20 numbers and units right, but none of those responses also matched every source field.

In the [Qwen3.8 Flash Next run](runs/host-flash.json), seven replies hit the output limit without a decodable answer. That accounts for 31 of its 32 invalid answers. The reported score includes all 100 questions. Raising the cap would change the protocol.

### Nemotron on OpenRouter

On December 26, 2026, [Super VL](runs/or-nvidia-nemotron-3-5-super-vl.json) matched 65 of 98 final values and units. On 44 of those 65 answers, at least one supporting field was wrong. For example, it got [NVIDIA's revenue growth](https://bortlesboat.github.io/sec-filing-checks/#all/nvda_revenue) right at 114.20%. It copied 60,922 and 130,497 from a table in millions into fields that asked for whole dollars. The percentage survives that mistake because both numbers have the same scale.

[Lightning](runs/or-nvidia-nemotron-3-5-lightning.json) resumed after seven filings and kept the original replies. Six replies contained invalid JSON, affecting 23 of its 28 invalid answers. Each run has 23 responses from Nvidia. All 46 reported zero cost.

To reproduce these runs with the settings above, choose fresh output paths. If interrupted, repeat the command with `--resume`.

```sh
python -m leaderboard.run --openrouter nvidia/nemotron-3.5-super-vl:free --out super-vl.json
python -m leaderboard.run --openrouter nvidia/nemotron-3.5-lightning:free --out lightning.json
```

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
- Temperature is 0.2 and the output cap is 1,536 tokens. Local Ollama runs request thinking off. OpenRouter requests reasoning off. Volunteer workers use their own defaults. Providers can implement sampling differently. One run does not measure variability.
- The compact reply includes the filing accession once and maps each ID to `[dates, inputs, unit, value]`. Per-share items append a fifth field for the share basis. The inputs must follow the order specified in each question. An unavailable filing requires `null`. The [decoder](score.py) converts this structure to the existing grader format without correcting numbers, units or dates. A single outer Markdown JSON fence is allowed. Duplicate keys, invalid JSON or unexpected question IDs invalidate that filing response.
- Numbers use exact decimal comparison. The reference grader computes ratios as fractions and rounds only the final value to two decimals, with ties away from zero. There is no tolerance interval.
- The dataset and reference answers are public. These scores describe a model and serving configuration on this fixed task. They cannot prove that models have never seen the answers. They do not establish which model performs best on financial analysis in general.

## Submit a reproducible run

Share the exact command, model version, completion dates, execution settings and any service interruptions. Include a complete, reviewed JSON response file under `leaderboard/runs/`. Never include credentials, machine names, private reasoning, request IDs or account details. Avoid cherry-picking among runs. The table accepts one entry per provider, model and local weight digest.

Run `python -m leaderboard.build` and `python -m unittest -v`. Review the generated [README table](../README.md) and [interactive page](../docs/index.html). Anyone can fabricate a log. Public review and reproducible commands matter even when every file passes validation.

After a change passes CI on `main`, maintainers publish just the contents of `docs/` at the root of the `gh-pages` branch. Check both the page and the JSON download against the reviewed build.
