# Changelog

## 0.1.0

- Package the FastAPI service under `src/` with locked dependencies and a same-origin dashboard.
- Protect processing routes with an operator key and limit processing requests.
- Bound PDF upload, parsing, and OCR work and preserve the extraction response fields.
- Validate structured model output and report upstream errors without exposing provider details.
- Expire new MongoDB uploads and analyses and preserve support for existing records.
- Add reproducible native and Compose demos, automated checks, and contribution guidance.
