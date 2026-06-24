"""CRM status client for check_user_status.php, with a short TTL cache.

VERIFIED behaviour (2026-06-15):
  - GET .../check_user_status.php           -> {"success":false,"message":"Invalid or missing user_id parameter."}
  - GET .../check_user_status.php?user_id=N -> {"status":"not_logged_in","gif":"not-logged-in.gif","profile_picture":null}
    (every id probed was not_logged_in; the logged-in field shape is not yet known.)

Parsing is intentionally tolerant: we normalize the handful of fields we expect
to surface on the dashboard, and pass through the full raw payload so nothing is
lost once a logged-in response reveals more fields (name / login time / task /
project / occupancy). When Yash provides a real logged-in sample, only
`normalize()` needs editing.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import requests

# Common alternative key names a CRM might use; first hit wins. Extend freely
# once the real logged-in payload is known.
_FIELD_ALIASES = {
    "name": ["name", "full_name", "employee_name", "user_name", "username"],
    "login_time": ["login_time", "login", "logged_in_at", "login_at", "punch_in"],
    "task": ["task", "current_task", "activity", "work"],
    "project": ["project", "current_project", "project_name"],
    "occupancy": ["occupancy", "occupancy_percent", "utilization", "productivity"],
}


def _first(payload: Dict[str, Any], keys) -> Optional[Any]:
    for k in keys:
        if k in payload and payload[k] not in (None, ""):
            return payload[k]
    return None


def normalize(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Map a raw CRM payload to the dashboard's expected fields.

    VERIFIED check_user_status.php vocabulary: `not_logged_in` when off; otherwise
    one of idle / calling / running / on_break / auto_break / lunch_dinner_break /
    tea_break / meeting_break (= logged in, with that activity).
    """
    status_raw = str(payload.get("status", "")).strip().lower()
    not_logged = status_raw in ("", "not_logged_in", "logout", "offline")
    logged_in = bool(status_raw) and not not_logged
    # human-friendly activity label
    labels = {
        "idle": "Idle", "calling": "On call", "running": "On task",
        "on_break": "On break", "auto_break": "Auto break",
        "lunch_dinner_break": "Lunch/Dinner", "tea_break": "Tea break",
        "meeting_break": "Meeting", "not_logged_in": "Not logged in",
    }
    norm = {
        "logged_in": logged_in,
        "status": payload.get("status") or "unknown",
        "activity": labels.get(status_raw, payload.get("status") or "unknown"),
        "profile_picture": payload.get("profile_picture"),
    }
    for field, aliases in _FIELD_ALIASES.items():
        val = _first(payload, aliases)
        if val is not None:
            norm[field] = val
    return norm


class CRMClient:
    def __init__(self, base_url: str, ttl_sec: float = 8.0, timeout: float = 6.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.ttl_sec = ttl_sec
        self.timeout = timeout
        self._cache: Dict[str, tuple[float, Dict[str, Any]]] = {}
        self._lock = threading.Lock()
        self._session = requests.Session()
        # roster (all users) cache
        self._users_cache: Optional[tuple[float, List[Dict[str, Any]]]] = None
        self._users_lock = threading.Lock()
        self._users_ttl = 60.0
        # image base derived from CRM base (.../api -> .../upload/employee_image/)
        root = self.base_url[:-4] if self.base_url.endswith("/api") else self.base_url
        self._image_base = root + "/upload/employee_image/"

    def get_status(self, user_id: str) -> Dict[str, Any]:
        """Return {ok, normalized..., raw, error?} for a CRM user_id (cached)."""
        if not user_id or user_id == "REPLACE_WITH_USER_ID":
            return {"ok": False, "status": "unmapped", "logged_in": False,
                    "error": "no CRM user_id mapped for this identity"}

        now = time.time()
        with self._lock:
            hit = self._cache.get(user_id)
            if hit and now - hit[0] < self.ttl_sec:
                return hit[1]

        result = self._fetch(user_id)
        with self._lock:
            self._cache[user_id] = (now, result)
        return result

    # ---- roster (all users) ---------------------------------------------
    def list_users(self, force: bool = False) -> List[Dict[str, Any]]:
        """Fetch the full employee roster from user_details.php (cached ~60s).

        Returns only safe fields — id, name, department, role, status, image.
        The CRM endpoint also returns sensitive data (password/salary/etc.);
        those are deliberately dropped here and never stored.
        """
        now = time.time()
        with self._users_lock:
            if not force and self._users_cache and now - self._users_cache[0] < self._users_ttl:
                return self._users_cache[1]

        users: List[Dict[str, Any]] = []
        try:
            resp = self._session.get(f"{self.base_url}/user_details.php", timeout=self.timeout)
            resp.raise_for_status()
            payload = resp.json()
        except (requests.RequestException, ValueError):
            # on failure, return last good cache if any
            return self._users_cache[1] if self._users_cache else []

        if isinstance(payload, dict) and payload.get("success"):
            for u in payload.get("data", []):
                uid = str(u.get("user_id", "")).strip()
                if not uid:
                    continue
                last = str(u.get("lastname", "")).strip()
                name = u.get("name") or uid
                if last and last.upper() != "NA":
                    name = f"{name} {last}".strip()
                img = u.get("image")
                image_url = self._image_base + quote(img) if img else None
                users.append({
                    "user_id": uid,
                    "name": name,
                    "department": u.get("department") or "",
                    "role": u.get("roles") or u.get("type") or "",
                    "status": u.get("status") or "",
                    "is_logged_in": bool(u.get("is_logged_in")),
                    "image_url": image_url,
                })

        with self._users_lock:
            self._users_cache = (now, users)
        return users

    def get_user_name(self, user_id: str) -> Optional[str]:
        for u in self.list_users():
            if u["user_id"] == user_id:
                return u["name"]
        return None

    def _fetch(self, user_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/check_user_status.php"
        try:
            resp = self._session.get(url, params={"user_id": user_id}, timeout=self.timeout)
            resp.raise_for_status()
            payload = resp.json()
        except requests.RequestException as e:
            return {"ok": False, "status": "unreachable", "logged_in": False, "error": str(e)}
        except ValueError as e:
            return {"ok": False, "status": "bad_json", "logged_in": False, "error": str(e)}

        if isinstance(payload, dict) and payload.get("success") is False:
            return {"ok": False, "status": "error", "logged_in": False,
                    "error": payload.get("message", "CRM returned success=false"),
                    "raw": payload}

        result = {"ok": True, "user_id": user_id, "raw": payload}
        result.update(normalize(payload if isinstance(payload, dict) else {}))
        return result
