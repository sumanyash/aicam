"""FastAPI app: dashboard, live state, snapshots, WS push, and an admin panel.

Public/operator:
  GET  /                 -> dashboard.html
  GET  /state            -> JSON, all cameras (detections + merged CRM status)
  GET  /snapshot/{ch}    -> latest annotated JPEG for a channel
  GET  /healthz          -> liveness + summary
  WS   /ws               -> pushes /state JSON ~1x/sec

Admin (enrollment; behind basic-auth):
  GET    /admin                       -> admin.html
  GET    /api/users                   -> list users + photo counts
  POST   /api/users                   -> add/update user (name, crm_user_id)
  DELETE /api/users/{crm_user_id}     -> delete user + photos + embeddings
  POST   /api/users/{crm_user_id}/photos -> upload photo(s); auto-enroll
"""
from __future__ import annotations

import asyncio
import os
import re
import secrets
import threading
import time
from typing import List

import cv2
import numpy as np
import yaml
from dotenv import load_dotenv
from fastapi import (Depends, FastAPI, File, Form, HTTPException, Response,
                     UploadFile, WebSocket, WebSocketDisconnect, status)
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from . import db
from .crm_client import CRMClient
from .face_engine import FaceEngine
from .rtsp_worker import CameraWorker, build_url
from .state import STATE

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CONFIG_PATH = os.path.join(ROOT, "config.yaml")
WEB_DIR = os.path.join(ROOT, "web")
ENROLL_DIR = os.path.join(ROOT, "enroll")

load_dotenv(os.path.join(ROOT, ".env"))


def load_config() -> dict:
    with open(CONFIG_PATH, "r") as f:
        cfg = yaml.safe_load(f)
    cfg["_dvr_host"] = os.environ.get("DVR_HOST", "")
    cfg["_dvr_user"] = os.environ.get("DVR_USER", "")
    cfg["_dvr_pass"] = os.environ.get("DVR_PASS", "")
    cfg["_crm_base"] = os.environ.get("CRM_BASE", "")
    return cfg


app = FastAPI(title="Avyukta Vision", version="0.2")
_workers: List[CameraWorker] = []

# ---- basic-auth (set DASHBOARD_USER/PASS in .env) -------------------------
_security = HTTPBasic(auto_error=False)


def require_auth(creds: HTTPBasicCredentials = Depends(_security)) -> None:
    want_user = os.environ.get("DASHBOARD_USER", "")
    want_pass = os.environ.get("DASHBOARD_PASS", "")
    if not want_user and not want_pass:
        return  # auth disabled
    ok = (
        creds is not None
        and secrets.compare_digest(creds.username, want_user)
        and secrets.compare_digest(creds.password, want_pass)
    )
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized",
            headers={"WWW-Authenticate": "Basic"},
        )


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", s.strip()) or "x"


# ---- lifecycle -----------------------------------------------------------
@app.on_event("startup")
def _startup() -> None:
    cfg = load_config()
    app.state.cfg = cfg

    db.init_db()

    engine = FaceEngine(
        model_name=cfg.get("model_name", "buffalo_l"),
        det_size=int(cfg.get("det_size", 640)),
        match_threshold=float(cfg.get("match_threshold", 0.45)),
        min_det_score=float(cfg.get("min_det_score", 0.5)),
    )
    app.state.engine = engine
    threading.Thread(target=engine.warmup, name="warmup", daemon=True).start()

    crm = CRMClient(cfg["_crm_base"])
    app.state.crm = crm

    template = cfg["rtsp_template"]
    default_stream = int(cfg.get("stream", 0))
    for cam in cfg.get("cameras", []):
        ch = int(cam["channel"])
        stream = int(cam.get("stream", default_stream))
        url = build_url(template, cfg["_dvr_host"], cfg["_dvr_user"], cfg["_dvr_pass"], ch, stream)
        worker = CameraWorker(
            channel=ch,
            location=cam.get("location", f"Channel {ch}"),
            url=url,
            engine=engine,
            crm=crm,
            state=STATE,
            sample_interval_sec=float(cfg.get("sample_interval_sec", 1.0)),
            jpeg_quality=int(cfg.get("jpeg_quality", 80)),
            reconnect_delay_sec=float(cfg.get("reconnect_delay_sec", 3.0)),
        )
        worker.start()
        _workers.append(worker)


@app.on_event("shutdown")
def _shutdown() -> None:
    for w in _workers:
        w.stop()


# ---- operator views ------------------------------------------------------
@app.get("/", dependencies=[Depends(require_auth)])
def index():
    path = os.path.join(WEB_DIR, "dashboard.html")
    if not os.path.exists(path):
        return JSONResponse({"error": "dashboard.html not found"}, status_code=404)
    return FileResponse(path)


@app.get("/state", dependencies=[Depends(require_auth)])
def get_state():
    return {"cameras": STATE.get_all()}


@app.get("/snapshot/{channel}", dependencies=[Depends(require_auth)])
def snapshot(channel: int):
    jpeg = STATE.get_snapshot(channel)
    if jpeg is None:
        raise HTTPException(status_code=503, detail="no frame yet for this channel")
    return Response(content=jpeg, media_type="image/jpeg",
                    headers={"Cache-Control": "no-store"})


@app.get("/healthz")
def healthz():
    engine = getattr(app.state, "engine", None)
    return {
        "ok": True,
        "enrolled": engine.enrolled_count if engine else 0,
        "cameras": [
            {"channel": r.get("channel"), "status": r.get("camera_status"),
             "people": len(r.get("people", []))}
            for r in STATE.get_all()
        ],
    }


# ---- admin: user + enrollment management ---------------------------------
@app.get("/admin", dependencies=[Depends(require_auth)])
def admin_page():
    path = os.path.join(WEB_DIR, "admin.html")
    if not os.path.exists(path):
        return JSONResponse({"error": "admin.html not found"}, status_code=404)
    return FileResponse(path)


@app.get("/api/users", dependencies=[Depends(require_auth)])
def api_list_users():
    return {"users": db.list_users()}


@app.get("/api/crm_users", dependencies=[Depends(require_auth)])
def api_crm_users(force: bool = False):
    """Full CRM roster merged with local enrollment status (photo counts)."""
    crm_users = app.state.crm.list_users(force=force)
    enrolled = {u["crm_user_id"]: u["photo_count"] for u in db.list_users()}
    for u in crm_users:
        u["photo_count"] = enrolled.get(u["user_id"], 0)
        u["enrolled"] = u["photo_count"] > 0
    return {
        "users": crm_users,
        "count": len(crm_users),
        "enrolled_count": sum(1 for u in crm_users if u["enrolled"]),
    }


@app.post("/api/users", dependencies=[Depends(require_auth)])
def api_add_user(name: str = Form(...), crm_user_id: str = Form(...)):
    name, crm_user_id = name.strip(), crm_user_id.strip()
    if not name or not crm_user_id:
        raise HTTPException(status_code=400, detail="name and crm_user_id are required")
    db.add_user(crm_user_id, name)
    return {"ok": True, "user": {"crm_user_id": crm_user_id, "name": name}}


@app.delete("/api/users/{crm_user_id}", dependencies=[Depends(require_auth)])
def api_delete_user(crm_user_id: str):
    existed = db.delete_user(crm_user_id)  # cascades embeddings
    # remove stored photos for this user
    pdir = os.path.join(ENROLL_DIR, _slug(crm_user_id))
    if os.path.isdir(pdir):
        for f in os.listdir(pdir):
            try:
                os.remove(os.path.join(pdir, f))
            except OSError:
                pass
        try:
            os.rmdir(pdir)
        except OSError:
            pass
    app.state.engine.reload_from_db()
    if not existed:
        raise HTTPException(status_code=404, detail="user not found")
    return {"ok": True}


def _store_photos_sync(crm_user_id: str, payloads: list) -> dict:
    """CPU-bound enrollment (runs in a thread): detect+embed+save each photo."""
    engine: FaceEngine = app.state.engine
    pdir = os.path.join(ENROLL_DIR, _slug(crm_user_id))
    os.makedirs(pdir, exist_ok=True)

    results = []
    for filename, raw in payloads:
        img = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            results.append({"file": filename, "ok": False, "reason": "unreadable image"})
            continue
        det = engine.embed_largest_face(img)
        if det is None:
            results.append({"file": filename, "ok": False, "reason": "no face detected"})
            continue
        fname = f"{int(time.time()*1000)}_{_slug(filename or 'photo.jpg')}"
        cv2.imwrite(os.path.join(pdir, fname), img)
        db.add_embedding(crm_user_id, det.embedding, source=fname)
        results.append({"file": filename, "ok": True, "det_score": round(det.det_score, 3)})

    engine.reload_from_db()
    added = sum(1 for r in results if r["ok"])
    return {"ok": True, "added": added, "photo_count": db.count_embeddings(crm_user_id),
            "results": results}


async def _store_photos(crm_user_id: str, files: List[UploadFile]) -> dict:
    """Read uploads (async), then run the heavy detect+embed off the event loop."""
    payloads = [(up.filename, await up.read()) for up in files]
    return await asyncio.to_thread(_store_photos_sync, crm_user_id, payloads)


@app.post("/api/users/{crm_user_id}/photos", dependencies=[Depends(require_auth)])
async def api_upload_photos(crm_user_id: str, files: List[UploadFile] = File(...)):
    if not db.get_user(crm_user_id):
        name = app.state.crm.get_user_name(crm_user_id)
        if not name:
            raise HTTPException(status_code=404, detail="user not found in CRM roster")
        db.add_user(crm_user_id, name)
    return await _store_photos(crm_user_id, files)


@app.post("/api/users/{crm_user_id}/link", dependencies=[Depends(require_auth)])
def api_user_link(crm_user_id: str):
    """Generate (or fetch) a personal self-service upload link for a CRM user."""
    if not db.get_user(crm_user_id):
        name = app.state.crm.get_user_name(crm_user_id)
        if not name:
            raise HTTPException(status_code=404, detail="user not found in CRM roster")
        db.add_user(crm_user_id, name)
    token = db.get_or_create_token(crm_user_id)
    return {"ok": True, "token": token, "path": f"/u/{token}"}


# ---- public self-service upload (token-gated, NO admin auth) --------------
def _self_user_info(token: str) -> dict:
    user = db.get_user_by_token(token)
    if not user:
        raise HTTPException(status_code=404, detail="invalid or expired link")
    uid = user["crm_user_id"]
    name, image_url = user["name"], None
    for u in app.state.crm.list_users():
        if u["user_id"] == uid:
            name, image_url = u["name"], u["image_url"]
            break
    return {"user_id": uid, "name": name, "image_url": image_url,
            "photo_count": db.count_embeddings(uid)}


@app.get("/u/{token}")
def self_page(token: str):
    path = os.path.join(WEB_DIR, "self.html")
    if not os.path.exists(path):
        return JSONResponse({"error": "self.html not found"}, status_code=404)
    return FileResponse(path)


@app.get("/api/u/{token}")
def api_self_info(token: str):
    return {"ok": True, **_self_user_info(token)}


@app.post("/api/u/{token}/photos")
async def api_self_upload(token: str, files: List[UploadFile] = File(...)):
    info = _self_user_info(token)  # 404s on bad token
    return await _store_photos(info["user_id"], files)


# ---- public SINGLE-LINK self-enroll (search your name -> scan face) --------
@app.get("/enroll")
def enroll_page():
    path = os.path.join(WEB_DIR, "enroll.html")
    if not os.path.exists(path):
        return JSONResponse({"error": "enroll.html not found"}, status_code=404)
    return FileResponse(path)


@app.get("/api/enroll_search")
def api_enroll_search(q: str = ""):
    """Public search of the CRM roster by name / id / department (safe fields only)."""
    q = (q or "").strip().lower()
    if not q:
        return {"users": []}
    enrolled = {u["crm_user_id"]: u["photo_count"] for u in db.list_users()}
    out = []
    for u in app.state.crm.list_users():
        if q in u["name"].lower() or q in u["user_id"].lower() or q in (u["department"] or "").lower():
            out.append({"user_id": u["user_id"], "name": u["name"],
                        "department": u["department"], "image_url": u["image_url"],
                        "photo_count": enrolled.get(u["user_id"], 0)})
        if len(out) >= 20:
            break
    return {"users": out}


@app.post("/api/enroll/{crm_user_id}/photos")
async def api_enroll_upload(crm_user_id: str, files: List[UploadFile] = File(...)):
    """Public face upload for a CRM user (single-link flow)."""
    if not db.get_user(crm_user_id):
        name = app.state.crm.get_user_name(crm_user_id)
        if not name:
            raise HTTPException(status_code=404, detail="user not found in CRM")
        db.add_user(crm_user_id, name)
    return await _store_photos(crm_user_id, files)


# ---- websocket -----------------------------------------------------------
@app.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            await websocket.send_json({"cameras": STATE.get_all()})
            await asyncio.sleep(1.0)
    except WebSocketDisconnect:
        return
    except Exception:
        return
