#!/bin/bash
# Starts the server on port 8080. Uses vmm-web/.venv if it exists.
cd "$(dirname "$0")/backend" || exit 1
PYTHON=../.venv/bin/python
[ -x "$PYTHON" ] || PYTHON=python3
# One process only: it owns the hardware. No --reload, which would restart it during data taking.
exec "$PYTHON" -m uvicorn main:app --host "${SNUSRS_HOST:-0.0.0.0}" --port "${SNUSRS_PORT:-8080}" \
  --timeout-graceful-shutdown 5
