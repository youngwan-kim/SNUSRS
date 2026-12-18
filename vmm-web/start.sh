#!/bin/bash
# Starts the server on port 8080. Uses vmm-web/.venv if it exists.
# Folders and files given relative to where the command was started, before leaving it
for name in SNUSRS_CONFIG_DIR SNUSRS_DATA_DIR SNUSRS_PASSWORD_FILE; do
  value=${!name}
  [[ -n $value && $value != /* && $value != "~"* ]] && export "$name=$PWD/$value"
done
cd "$(dirname "$0")/backend" || exit 1
PYTHON=../.venv/bin/python
[ -x "$PYTHON" ] || PYTHON=python3
# One process only: it owns the hardware. No --reload, which would restart it during data taking.
exec "$PYTHON" -m uvicorn main:app --host "${SNUSRS_HOST:-0.0.0.0}" --port "${SNUSRS_PORT:-8080}" \
  --timeout-graceful-shutdown 5
