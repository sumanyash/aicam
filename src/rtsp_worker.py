"""Per-camera RTSP capture + face recognition + CRM merge.

One CameraWorker thread per camera:
  - opens the VERIFIED path-embedded-credential RTSP URL over TCP,
  - drains the decoder buffer and PROCESSES ~1 frame/sec (sample_interval_sec),
  - runs the shared FaceEngine, looks up CRM status for recognized people,
  - draws boxes + labels server-side and publishes record + JPEG to LiveState,
  - auto-reconnects on read failure (DVRs drop connections).
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any, Dict, List

import cv2
import numpy as np

from .crm_client import CRMClient
from .face_engine import FaceEngine
from .state import LiveState

# Force TCP transport for the FFMPEG backend (avoids UDP packet loss / artifacts).
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")

_BOX_KNOWN = (40, 200, 80)     # green (BGR)
_BOX_UNKNOWN = (60, 60, 220)   # red (BGR)


class CameraWorker(threading.Thread):
    def __init__(
        self,
        channel: int,
        location: str,
        url: str,
        engine: FaceEngine,
        crm: CRMClient,
        state: LiveState,
        sample_interval_sec: float = 1.0,
        jpeg_quality: int = 80,
        reconnect_delay_sec: float = 3.0,
    ) -> None:
        super().__init__(daemon=True, name=f"cam{channel}")
        self.channel = channel
        self.location = location
        self.url = url
        self.engine = engine
        self.crm = crm
        self.state = state
        self.sample_interval_sec = sample_interval_sec
        self.jpeg_quality = jpeg_quality
        self.reconnect_delay_sec = reconnect_delay_sec
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    # ---- main loop -------------------------------------------------------
    def run(self) -> None:
        while not self._stop.is_set():
            self.state.set_status(self.channel, self.location, "connecting")
            cap = cv2.VideoCapture(self.url, cv2.CAP_FFMPEG)
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass

            if not cap.isOpened():
                self.state.set_status(self.channel, self.location, "down",
                                      "could not open stream (DVR unreachable?)")
                cap.release()
                self._sleep(self.reconnect_delay_sec)
                continue

            self._consume(cap)
            cap.release()
            if not self._stop.is_set():
                self.state.set_status(self.channel, self.location, "reconnecting")
                self._sleep(self.reconnect_delay_sec)

    def _consume(self, cap: "cv2.VideoCapture") -> None:
        last_proc = 0.0
        fail_count = 0
        while not self._stop.is_set():
            ok = cap.grab()  # cheap: advance the stream, decode only when we process
            if not ok:
                fail_count += 1
                if fail_count >= 10:
                    self.state.set_status(self.channel, self.location, "down",
                                          "read failures, reconnecting")
                    return
                self._sleep(0.2)
                continue
            fail_count = 0

            now = time.time()
            if now - last_proc < self.sample_interval_sec:
                continue
            last_proc = now

            ok, frame = cap.retrieve()
            if not ok or frame is None:
                continue
            try:
                self._process_frame(frame)
            except Exception as e:  # never let one bad frame kill the worker
                self.state.set_status(self.channel, self.location, "live",
                                      f"frame error: {e}")

    # ---- per-frame processing -------------------------------------------
    def _process_frame(self, frame: np.ndarray) -> None:
        detections = self.engine.detect(frame)
        people: List[Dict[str, Any]] = []

        for det in detections:
            person: Dict[str, Any] = {
                "name": det.name,
                "crm_user_id": det.crm_user_id,
                "bbox": list(det.bbox),
                "distance": round(det.distance, 3),
                "det_score": round(det.det_score, 3),
            }
            if det.name != "unknown" and det.crm_user_id:
                person["crm"] = self.crm.get_status(det.crm_user_id)
            people.append(person)
            self._draw(frame, det, person.get("crm"))

        _, buf = cv2.imencode(
            ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), self.jpeg_quality]
        )
        record = {
            "channel": self.channel,
            "location": self.location,
            "camera_status": "live",
            "camera_detail": "",
            "people": people,
            "ts": time.time(),
        }
        self.state.update(self.channel, record, jpeg=buf.tobytes())

    def _draw(self, frame: np.ndarray, det, crm: Dict[str, Any] | None) -> None:
        x1, y1, x2, y2 = det.bbox
        known = det.name != "unknown"
        color = _BOX_KNOWN if known else _BOX_UNKNOWN
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)

        label = det.name if known else "unknown"
        if crm:
            if crm.get("logged_in"):
                label += " | logged in"
            elif crm.get("status") not in (None, "unknown"):
                label += f" | {crm.get('status')}"
            task = crm.get("task")
            if task:
                label += f" | {task}"

        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        ly = max(0, y1 - th - 6)
        cv2.rectangle(frame, (x1, ly), (x1 + tw + 6, ly + th + 6), color, -1)
        cv2.putText(frame, label, (x1 + 3, ly + th + 1),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)

    def _sleep(self, seconds: float) -> None:
        # interruptible sleep so stop() is responsive
        self._stop.wait(seconds)


def build_url(template: str, host: str, user: str, password: str, channel: int, stream: int) -> str:
    return template.format(host=host, user=user, **{"pass": password}, ch=channel, stream=stream)
