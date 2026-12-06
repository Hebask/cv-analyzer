# Contributing

Create a branch from the default branch and open a focused PR. Describe the affected API or dashboard behavior and report the checks you ran. Use Conventional Commit subjects such as `fix(ocr): handle rasterization timeouts` and add a changelog entry for user-facing changes.

## Verify locally

Install the [Linux OCR tools](README.md#run-locally-on-linux), then run the same checks as CI.

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest --cov
uv build
```

Use generated PDFs and synthetic provider responses for reproducible tests. Keep sample CV data, credentials, and unredacted logs out of commits and issue attachments.

## Releases

After checks pass and the PR is squash-merged, tag the verified default-branch commit. Use the changelog as the basis for release notes and report which OCR, database, and provider paths were exercised.
