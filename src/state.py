"""Thread-safe live state shared between camera workers and the API.

Each camera worker writes its latest detection record and its latest annotated
JPEG here; the API reads them for /state, /snapshot and the websocket push.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional


class LiveState:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        # channel -> record dict (see CameraWorker for shape)
        self._records: Dict[int, Dict[str, Any]] = {}
        # channel -> latest annotated JPEG bytes
        self._snapshots: Dict[int, bytes] = {}

    def update(self, channel: int, record: Dict[str, Any], jpeg: Optional[bytes] = None) -> None:
        with self._lock:
            self._records[channel] = record
            if jpeg is not None:
                self._snapshots[channel] = jpeg

    def set_status(self, channel: int, location: str, status: str, detail: str = "") -> None:
        """Lightweight status update for connection lifecycle (connecting / down / live)."""
        with self._lock:
            rec = self._records.get(channel, {})
            rec.update(
                {
                    "channel": channel,
                    "location": location,
                    "camera_status": status,
                    "camera_detail": detail,
                    "ts": time.time(),
                }
            )
            rec.setdefault("people", [])
            self._records[channel] = rec

    def get_all(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [self._records[ch] for ch in sorted(self._records.keys())]

    def get(self, channel: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            rec = self._records.get(channel)
            return dict(rec) if rec else None

    def get_snapshot(self, channel: int) -> Optional[bytes]:
        with self._lock:
            return self._snapshots.get(channel)


# Module-level singleton used by workers + API.
STATE = LiveState()
