# API guide

The default local base URL is `http://127.0.0.1:8000`. FastAPI serves [interactive documentation](http://127.0.0.1:8000/docs) and the generated [OpenAPI document](http://127.0.0.1:8000/openapi.json).

| Method and route | Purpose |
| --- | --- |
| `GET /live` | Checks that the process can serve requests. |
| `GET /health` | Checks MongoDB. Returns `{"status":"ok","mongo":"connected"}` when healthy and 503 when the database is unavailable. |
| `POST /cv/upload` | Accepts a PDF and user label as multipart fields, extracts text, and stores a timed copy of that text. |
| `POST /cv/analyze` | Reviews extracted text against role requirements and returns validated structured output. Requires a configured model provider. |

Protected endpoints take the operator key in the `X-API-Key` header. Missing or invalid authorization returns 401 when an operator key is configured. A missing operator key returns 503. The per-process rate limit allows 20 protected requests per IP per minute by default. Requests over the limit return 429 with `Retry-After`. Set `RATE_LIMIT_REQUESTS` and `RATE_LIMIT_WINDOW_SECONDS` to adjust the limit.

## Upload a PDF

Use the [synthetic example](../README.md#try-a-synthetic-cv) with the multipart fields `user_id` and `file`. A successful response contains these fields.

| Field | Meaning |
| --- | --- |
| `id` | MongoDB identifier used as `cv_id` in a review. |
| `text_source` | `pypdf` for embedded text or `ocr` for scanned pages. |
| `extracted_chars` | Number of characters in the extracted text. |
| `extracted_preview` | Preview of up to 600 characters. |

The default limits are 10 MiB per upload, eight pages per PDF, and 24,000 extracted characters. Adjust `MAX_UPLOAD_BYTES`, `MAX_PDF_PAGES`, and `MAX_EXTRACTED_CHARS` in the runtime environment. The OCR path enforces a per-document timeout through `OCR_TIMEOUT_SECONDS`.

## Analyze the extracted text

Set `CV_ANALYZER_CV_ID` to the ID from the upload response. This command sends fictional role requirements.

```bash
printf 'X-API-Key: %s\n' "$CV_ANALYZER_API_KEY" |
  curl -fsS --header @- --header 'Content-Type: application/json' \
    --data "{\"cv_id\":\"$CV_ANALYZER_CV_ID\",\"requirements\":{\"role\":\"Backend engineer\",\"must_have\":[\"Python\"],\"nice_to_have\":[\"SQLite\"]}}" \
    http://127.0.0.1:8000/cv/analyze
```

The request takes `cv_id` and an optional `requirements` object. The object may contain up to 12,000 bytes of UTF-8 JSON. Omitting it uses general review requirements.

A successful response contains `analysis_id`, `cv_id`, `overall_score`, and `analysis`. The nested analysis includes candidate, summary, skills, experience, education, projects, certifications, scoring, and metadata fields. Unknown or expired CVs return 404. An unavailable provider configuration returns 503. Provider timeouts return 504 and invalid provider responses return 502.
