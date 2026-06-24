#!/usr/bin/env bash
# Start Avyukta Vision in the background.
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-8088}"

if ss -tlnp 2>/dev/null | grep -q ":${PORT} "; then
  echo "Already running on :${PORT}"
  exit 0
fi

nohup env HOME=/root .venv/bin/python -m uvicorn src.api:app \
  --host 127.0.0.1 --port "${PORT}" > app.log 2>&1 &
echo $! > app.pid
echo "Started (pid $(cat app.pid)) on :${PORT}  ·  logs: $(pwd)/app.log"
