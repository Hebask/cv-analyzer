# CV Analyzer

[![CI](https://github.com/Hebask/cv-analyzer/actions/workflows/ci.yml/badge.svg)](https://github.com/Hebask/cv-analyzer/actions/workflows/ci.yml) [![Verified coverage baseline 93%](https://img.shields.io/badge/coverage_baseline-93%25-forestgreen)](https://github.com/Hebask/cv-analyzer/actions/workflows/ci.yml)

CV Analyzer extracts text from a PDF résumé and produces a structured review against role requirements. It reads a PDF directly when text is available and falls back to OCR for scanned pages. The FastAPI service and its local dashboard support repeatable demos with fictional documents.

## Architecture

![Dashboard served by the running local CV Analyzer](docs/images/local-ui.png)

```mermaid
flowchart LR
    Client[Browser or API client] --> API[FastAPI]
    API --> Extract[Bounded PDF extraction]
    Extract --> PDF[pypdf text extraction]
    Extract --> OCR[Poppler and Tesseract OCR]
    Extract --> DB[(MongoDB with expiration)]
    API --> Review[Structured review]
    DB --> Review
    Review --> Provider[OpenAI API]
    Review --> DB
```

The backend uses Python 3.12, FastAPI, Pydantic Settings, MongoDB, pypdf, Pillow, Poppler, Tesseract, and the OpenAI SDK. The dashboard is served from the same origin as the API.

## Run with Docker Compose

Install Docker and Compose. From the repository root, generate a local operator key and start the API and MongoDB.

```bash
export CV_ANALYZER_API_KEY
CV_ANALYZER_API_KEY="$(openssl rand -hex 32)"
docker compose up --build --detach
curl --retry 10 --retry-all-errors -fsS http://127.0.0.1:8000/live
curl -fsS http://127.0.0.1:8000/health
```

Open the [dashboard](http://127.0.0.1:8000/ui/) or [interactive API docs](http://127.0.0.1:8000/docs). Enter the generated operator key in the dashboard. Text extraction and OCR work with a local MongoDB instance. For live structured analysis, set your own `OPENAI_API_KEY` in the ignored local `.env` file before starting Compose. Use synthetic CVs for the demo.

Stop the services with `docker compose down`. Follow the [data handling notes](docs/data-handling.md) for storage and provider considerations.

## Run locally on Linux

Install Python 3.12, [uv](https://docs.astral.sh/uv/), and the OCR tools. Use an existing local MongoDB instance or start a dedicated instance.

```bash
sudo apt-get update
sudo apt-get install -y poppler-utils tesseract-ocr tesseract-ocr-eng
docker run --detach --rm --name cv-analyzer-dev-db \
  --publish 127.0.0.1:27017:27017 mongo:8.0
```

Start the API from the repository root.

```bash
uv sync --locked
export CV_ANALYZER_API_KEY
CV_ANALYZER_API_KEY="$(openssl rand -hex 32)"
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The default database is `cv_analyzer` on loopback. See [`.env.example`](.env.example) for overrides. To run live analysis, configure your provider key in the runtime environment. Poppler and Tesseract are discovered on `PATH` by default. On systems with separate installations, set `POPPLER_BIN` to the Poppler binary directory and `TESSERACT_CMD` to the Tesseract executable.

## Try a synthetic CV

In the terminal where you set the operator key for Compose, create a fictional one-page CV and upload it. If Uvicorn is running in the foreground, set the same key in a second terminal. The result includes the ID, extraction source, text length, and a short preview.

```bash
CV_ANALYZER_DEMO_DIR="$(mktemp -d)"
uv run python scripts/make_demo_pdf.py "$CV_ANALYZER_DEMO_DIR/demo-cv.pdf"
printf 'X-API-Key: %s\n' "$CV_ANALYZER_API_KEY" |
  curl -fsS --header @- --form 'user_id=demo' \
    --form "file=@$CV_ANALYZER_DEMO_DIR/demo-cv.pdf;type=application/pdf" \
    http://127.0.0.1:8000/cv/upload
```

With a provider key configured, use the returned `id` as `cv_id` in [a structured analysis request](docs/api.md). The dashboard supports the same upload and analysis flow.

## Limits

- The operator key grants access to the whole service. Treat the uploaded `user_id` as a label.
- OCR accuracy varies with image quality, document layout, and installed language data.
- MongoDB retains extracted text, document metadata, and structured analysis for 24 hours by default for new records. Older records without expiration metadata need a separate retention review.
- The configured model processes extracted text and can miss or invent details. Review its output before using it. Keep review and hiring decisions with people.

## Development

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest --cov
uv build
```

The tests use synthetic PDFs. Run `uv run pytest -m ocr` to exercise the installed OCR binaries. The model contract tests use a deterministic provider response.

[API guide](docs/api.md) · [Data handling](docs/data-handling.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [License](LICENSE)

The release baseline measured 93% coverage with real local OCR tests enabled. CI attaches fresh coverage reports. [Generated OpenAPI specification](openapi.json)
