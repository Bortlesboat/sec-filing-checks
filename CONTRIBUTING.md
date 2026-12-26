# Contributing to SEC Filing Checks

## Submit a model run

Pick an [open benchmark issue](https://github.com/Bortlesboat/sec-filing-checks/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22help%20wanted%22) or check the [leaderboard](https://bortlesboat.github.io/sec-filing-checks/) for a model you can reproduce. Comment on an issue before starting so people can coordinate. Work from a clean fork with Python 3.10+.

### Start without an API key

From the repository root, record the starting commit and check the current volunteer catalog.

```sh
git rev-parse HEAD
python -m leaderboard.run --horde koboldcpp/gemma-4-E4B-it --plan
```

If a matching worker is available, run the benchmark. These commands send only the public prompts to AI Horde. For public credit, add `--contributor YOUR-GITHUB-HANDLE` to the collection command. Omit the flag to leave your handle out of the log.

```sh
python -m leaderboard.run --horde koboldcpp/gemma-4-E4B-it --out run-gemma.json
python -m leaderboard.score run-gemma.json
```

If the worker disappears, keep your partial file and repeat the collection command with `--resume`. Use the same flags and model. Keep every answer, including mistakes, malformed replies and cutoffs. See the [runner guide](leaderboard/README.md#reproduce-with-python) for local Ollama, OpenRouter, Cloudflare, Groq, Gemini and the separate Cerebras trial.

### Prepare the pull request

1. Check that the scorer accepts all 23 filing responses. Inspect the log for credentials, private reasoning, request IDs and account details. If you find any, keep it private and report the problem without pasting the response.
2. Move the reviewed file to `leaderboard/runs/gemma4-e4b-horde.json` for a new entry. Use a unique filename with letters, numbers and hyphens for other models. Avoid the ignored `run-` prefix in the submitted filename.
3. For an **independent rerun**, use `leaderboard/replications/` instead. Match the original provider, exact model ID and local weight digest when applicable. Collect fresh replies. The builder rejects a copied log or a missing primary run. The original rank stays fixed.
4. Run the following offline checks. Commit the reviewed JSON and the generated changes in `README.md`, `docs/index.html` and `docs/results.json`.

```sh
python -m leaderboard.build
python -m leaderboard.build --check
python -m unittest -v test_check test_leaderboard test_providers
```

In your PR, include the starting commit, commands, model ID, provider, date, settings and any interruptions. Link one filing and explain one result. For example, did the answer use the quarter-end share count or the cover-page count? A low score is just as useful as a high one.

The [submission rules](leaderboard/README.md#submit-a-reproducible-run) apply to both kinds of run. CI recomputes the scores offline. A maintainer reviews the responses and the evidence before publication. Keep new benchmark questions and scoring changes in separate PRs.

## Add one case

Pick an SEC filing where a plausible interpretation changes the result. For example, a company might restate an earlier period after a split or present both restricted and unrestricted holdings.

1. Link the original document and acceptance record in [SOURCES.md](SOURCES.md). Include the table or note and the observation dates. Use public information only.
2. Choose a file in [the dataset](sec_filing_checks/data). Per-share records use normalized amounts. Treasury cases list the input names and normalized values in calculation order. Annual statement records use the printed amounts and separate multipliers for dollars and shares.
3. Write the question so one answer follows from the linked accession. Keep the ID stable and avoid giving away the result. Add a test in [test_check.py](test_check.py) that reconciles the answer against another line or reported total. Deliberately substitute the wrong number and confirm grading fails.
4. Update the case counts and run `python -m unittest -v`. For an existing case, check changes with `python check.py questions --id purr` and `python check.py answers --id purr`, substituting its ID.

Keep PRs small. Include the filing link, the mistake the case catches and the test result. Avoid committing model credentials, full filings, proprietary data or scratch predictions.

Prompt changes invalidate earlier results. Keep the published test set fixed and propose new questions separately for the next version.

For evaluation reports, include the dataset commit, selected IDs, model or parser version, source access method and failures by field. Identify synthetic examples and keep the reference answers outside the evaluation context.
