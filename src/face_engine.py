"""InsightFace wrapper: detect faces, embed, and match against enrolled people.

Uses the `buffalo_l` model pack on CPU (ctx_id=-1). Embeddings are L2-normalized
(InsightFace `normed_embedding`), so cosine similarity is a plain dot product and
cosine distance is `1 - similarity`.

The recognition gallery is loaded from the MySQL DB (see src/db.py): one averaged
embedding per enrolled user, keyed by their CRM user_id. Call reload_from_db()
after any enrollment change to rebuild it.

A single FaceEngine instance is shared across camera threads; inference is guarded
by a lock because InsightFace's FaceAnalysis.get is not guaranteed thread-safe.
At ~1 fps/camera, serialized inference is fine for Phase 1.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import List, Optional, Tuple

import numpy as np


@dataclass
class Detection:
    bbox: Tuple[int, int, int, int]  # x1, y1, x2, y2
    det_score: float
    embedding: np.ndarray            # L2-normalized, 512-d
    name: str = "unknown"
    crm_user_id: Optional[str] = None
    distance: float = 1.0            # cosine distance to best match


class FaceEngine:
    def __init__(
        self,
        model_name: str = "buffalo_l",
        det_size: int = 640,
        match_threshold: float = 0.45,
        min_det_score: float = 0.5,
    ) -> None:
        self.model_name = model_name
        self.det_size = det_size
        self.match_threshold = match_threshold
        self.min_det_score = min_det_score

        self._lock = threading.Lock()
        self._gallery_lock = threading.Lock()
        self._app = None  # lazy-initialized InsightFace FaceAnalysis

        # enrolled gallery (parallel arrays + matrix)
        self._ids: List[str] = []      # crm_user_id per row
        self._names: List[str] = []    # display name per row
        self._matrix: Optional[np.ndarray] = None  # (N, 512) normalized
        self.reload_from_db()

    # ---- model lifecycle -------------------------------------------------
    def _ensure_app(self):
        if self._app is None:
            # Imported lazily so importing this module is cheap (e.g. for enroll-only runs).
            from insightface.app import FaceAnalysis

            app = FaceAnalysis(name=self.model_name, providers=["CPUExecutionProvider"])
            app.prepare(ctx_id=-1, det_size=(self.det_size, self.det_size))
            self._app = app
        return self._app

    def warmup(self) -> None:
        """Force model load + a dummy inference so the first real frame isn't slow."""
        with self._lock:
            app = self._ensure_app()
            dummy = np.zeros((self.det_size, self.det_size, 3), dtype=np.uint8)
            app.get(dummy)

    # ---- enrollment gallery ---------------------------------------------
    def reload_from_db(self) -> int:
        """Rebuild the in-memory gallery from the DB. Safe to call any time."""
        from . import db

        gallery = db.get_gallery()  # [(crm_user_id, name, normalized_vec)]
        ids, names, vecs = [], [], []
        for uid, name, vec in gallery:
            v = np.asarray(vec, dtype=np.float32)
            n = np.linalg.norm(v)
            if n > 0:
                ids.append(uid)
                names.append(name)
                vecs.append(v / n)
        with self._gallery_lock:
            self._ids = ids
            self._names = names
            self._matrix = np.vstack(vecs) if vecs else None
        return len(ids)

    @property
    def enrolled_count(self) -> int:
        return len(self._ids)

    # ---- inference -------------------------------------------------------
    def detect(self, frame_bgr) -> List[Detection]:
        with self._lock:
            app = self._ensure_app()
            faces = app.get(frame_bgr)

        results: List[Detection] = []
        for f in faces:
            score = float(getattr(f, "det_score", 1.0))
            if score < self.min_det_score:
                continue
            emb = getattr(f, "normed_embedding", None)
            if emb is None:
                emb = f.embedding / (np.linalg.norm(f.embedding) + 1e-9)
            emb = np.asarray(emb, dtype=np.float32)
            x1, y1, x2, y2 = (int(v) for v in f.bbox)
            det = Detection(bbox=(x1, y1, x2, y2), det_score=score, embedding=emb)
            det.name, det.crm_user_id, det.distance = self._match(emb)
            results.append(det)
        return results

    def embed_largest_face(self, frame_bgr) -> Optional[Detection]:
        """Return the largest detected face (with embedding) or None. Used for enrollment."""
        dets = self.detect(frame_bgr)
        if not dets:
            return None
        return max(dets, key=lambda d: (d.bbox[2] - d.bbox[0]) * (d.bbox[3] - d.bbox[1]))

    def _match(self, emb: np.ndarray) -> Tuple[str, Optional[str], float]:
        with self._gallery_lock:
            matrix = self._matrix
            ids = self._ids
            names = self._names
        if matrix is None:
            return "unknown", None, 1.0
        sims = matrix @ emb                   # cosine similarity (both normalized)
        idx = int(np.argmax(sims))
        distance = float(1.0 - sims[idx])
        if distance <= self.match_threshold:
            return names[idx], ids[idx], distance
        return "unknown", None, distance
