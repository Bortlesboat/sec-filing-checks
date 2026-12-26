# Add one case

Pick an SEC filing where a plausible interpretation changes the result. For example, a company might restate an earlier period after a split or present both restricted and unrestricted holdings.

1. Link the original document and acceptance record in [SOURCES.md](SOURCES.md). Include the table or note and the observation dates. Use public information only.
2. Choose a file in [the dataset](sec_filing_checks/data). Per-share records use normalized amounts. Treasury cases list the input names and normalized values in calculation order. Annual statement records use the printed amounts and separate multipliers for dollars and shares.
3. Write the question so one answer follows from the linked accession. Keep the ID stable and avoid giving away the result. Add a test in [test_check.py](test_check.py) that reconciles the answer against another line or reported total. Deliberately substitute the wrong number and confirm grading fails.
4. Update the case counts and run `python -m unittest -v`. For an existing case, check changes with `python check.py questions --id purr` and `python check.py answers --id purr`, substituting its ID.

Keep PRs small. Include the filing link, the mistake the case catches and the test result. Avoid committing model credentials, full filings, proprietary data or scratch predictions.

For a leaderboard entry, follow the [run submission guide](leaderboard/README.md#submit-a-reproducible-run). Prompt changes invalidate earlier results. Keep the published test set fixed and propose new questions separately for the next version.

For evaluation reports, include the dataset commit, selected IDs, model or parser version, source access method and failures by field. Identify synthetic examples and keep the reference answers outside the evaluation context.
