#!/usr/bin/env bash
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"
override=$(mktemp)
demo_dir=$(mktemp -d)
demo="$demo_dir/demo.pdf"
project="cv-smoke-${RANDOM}"
export CV_ANALYZER_API_KEY
CV_ANALYZER_API_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(32))')

cat > "$override" <<'YAML'
services:
  api:
    ports: !override
      - "127.0.0.1::8000"
  mongo:
    volumes: !reset []
    tmpfs: ["/data/db:rw,size=1024m"]
YAML
compose=(docker compose --project-name "$project" -f compose.yml -f "$override")
trap '"${compose[@]}" down --volumes >/dev/null 2>&1 || true; rm -f -- "$override" "$demo"; rmdir "$demo_dir"' EXIT

docker build --secret id=build_ca,src=/etc/ssl/certs/ca-certificates.crt -t "$project-api" .
"${compose[@]}" up --no-build --detach --wait --wait-timeout 90
endpoint="http://$("${compose[@]}" port api 8000)"
curl -fsS "$endpoint/live" >/dev/null
curl --retry 5 --retry-all-errors -fsS "$endpoint/health" >/dev/null
curl -fsS "$endpoint/ui/" >/dev/null
curl -fsS "$endpoint/openapi.json" >/dev/null
"${compose[@]}" exec -T api tesseract --list-langs | grep -Fxq eng
"${compose[@]}" exec -T api pdftoppm -v >/dev/null 2>&1
python3 scripts/make_demo_pdf.py "$demo"
printf 'X-API-Key: %s\n' "$CV_ANALYZER_API_KEY" |
  curl -fsS --header @- --form 'user_id=synthetic-demo' \
    --form "file=@$demo;filename=demo.pdf;type=application/pdf" "$endpoint/cv/upload" |
  python3 -c 'import json, sys; result=json.load(sys.stdin); assert result["id"] and result["extracted_chars"]>100'
printf '%s\n' 'The container serves the UI and stores a synthetic PDF extraction in MongoDB.'
