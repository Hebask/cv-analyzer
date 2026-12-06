# Data handling

## Access

Bind the API to loopback for local use. Generate a unique operator key and keep it in the runtime environment. Supply the key to protected API routes or enter it in the dashboard for the current session. Keep the MongoDB port on loopback for direct local development or inside the Compose network.

The key authorizes an operator across the service. Every CV ID is accessible to an authorized operator. A deployment with multiple users needs per-user authorization and its own access review.

## Storage and expiration

The upload handler processes the PDF temporarily and persists the extracted text and document metadata in MongoDB. A review persists its structured output and links it to the upload ID. Use fictional data in demos, tests, GitHub issues, and screenshots.

`RETENTION_HOURS` sets the expiration window for new records and defaults to 24 hours. A review cannot outlive its source under the configured policy. Reads of new uploads check their expiration immediately. MongoDB's TTL monitor removes expired documents asynchronously, so physical deletion can lag behind expiration.

Legacy records without an `expires_at` field remain available. Review their retention requirements and existing backups separately before migrating or deleting them. TTL applies to active MongoDB records and does not govern exported copies or backups.

## Model processing

When a provider key is configured, a review sends the extracted CV text and role requirements to the OpenAI API. The operator controls which documents enter that flow. Provider data handling depends on the account's settings and policies and is separate from the MongoDB TTL. Text extraction and OCR run locally without making a model request.
