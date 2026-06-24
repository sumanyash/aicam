#!/usr/bin/env bash
# Stop Avyukta Vision (finds the process by port, kills by PID — safe).
cd "$(dirname "$0")"
PORT="${PORT:-8088}"
pid=$(ss -tlnp 2>/dev/null | grep ":${PORT} " | grep -oP 'pid=\K[0-9]+' | head -1)
if [ -z "$pid" ]; then
  echo "Not running on :${PORT}"
  rm -f app.pid
  exit 0
fi
kill "$pid" && echo "Stopped (pid $pid)"
rm -f app.pid
