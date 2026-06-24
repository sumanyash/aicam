"""Bulk-import enrollment from folders into the MySQL DB.

Layout:  enroll/<crm_user_id>/*.{jpg,jpeg,png}
         enroll/<crm_user_id>/name.txt   (optional display name; else folder name)

For each folder we (re)create the user and replace its embeddings with the
largest face from each photo. Re-running is idempotent (old embeddings for that
user are cleared first). The admin panel (/admin) is the normal way to enroll;
this CLI is for bulk initial loads.

Usage:  .venv/bin/python -m src.enroll
"""
from __future__ import annotations

import glob
import os
from typing import List

import cv2
import numpy as np

from . import db
from .face_engine import FaceEngine

ENROLL_DIR = os.path.join(os.path.dirname(__file__), "..", "enroll")
EXTS = ("*.jpg", "*.jpeg", "*.png", "*.JPG", "*.JPEG", "*.PNG")


def main() -> None:
    db.init_db()
    engine = FaceEngine()
    engine.warmup()

    enroll_dir = os.path.abspath(ENROLL_DIR)
    folders = sorted(
        d for d in os.listdir(enroll_dir) if os.path.isdir(os.path.join(enroll_dir, d))
    )
    if not folders:
        print(f"[enroll] No folders under {enroll_dir}. Use enroll/<crm_user_id>/*.jpg")
        return

    for crm_user_id in folders:
        pdir = os.path.join(enroll_dir, crm_user_id)
        name_file = os.path.join(pdir, "name.txt")
        name = crm_user_id
        if os.path.exists(name_file):
            with open(name_file) as f:
                name = f.read().strip() or crm_user_id

        paths: List[str] = []
        for ext in EXTS:
            paths.extend(glob.glob(os.path.join(pdir, ext)))
        paths = sorted(set(paths))
        if not paths:
            print(f"[enroll] {crm_user_id}: no images, skipped")
            continue

        db.add_user(crm_user_id, name)
        db.delete_embeddings(crm_user_id)  # idempotent re-import

        added = 0
        for p in paths:
            img = cv2.imread(p)
            if img is None:
                print(f"[enroll]   ! {os.path.basename(p)}: unreadable, skipped")
                continue
            det = engine.embed_largest_face(img)
            if det is None:
                print(f"[enroll]   ! {os.path.basename(p)}: 0 faces, skipped")
                continue
            db.add_embedding(crm_user_id, det.embedding, source=os.path.basename(p))
            added += 1
        print(f"[enroll] {crm_user_id} ({name}): {added}/{len(paths)} photo(s) enrolled")

    n = engine.reload_from_db()
    print(f"[enroll] Done. Gallery now has {n} user(s).")


if __name__ == "__main__":
    main()
