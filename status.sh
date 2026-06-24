#!/usr/bin/env bash
# Show whether Avyukta Vision is running + a health summary.
cd "$(dirname "$0")"
PORT="${PORT:-8088}"
pid=$(ss -tlnp 2>/dev/null | grep ":${PORT} " | grep -oP 'pid=\K[0-9]+' | head -1)
if [ -z "$pid" ]; then
  echo "STOPPED (nothing on :${PORT})"
  exit 1
fi
echo "RUNNING (pid $pid) on :${PORT}"
curl -s "http://127.0.0.1:${PORT}/healthz" | python3 -m json.tool 2>/dev/null || echo "(health endpoint not responding yet)"
