#!/usr/bin/env bash
# Native run helper for this server (Debian 12 + Python 3.11, no Docker needed).
set -euo pipefail
cd "$(dirname "$0")"

if [[ ! -d .venv ]]; then
  echo "[run] creating venv…"
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip wheel setuptools
  .venv/bin/pip install -r requirements.txt
fi

PORT="${PORT:-8088}"
echo "[run] starting Avyukta Vision on :$PORT"
exec .venv/bin/python -m uvicorn src.api:app --host 0.0.0.0 --port "$PORT"
