"""MySQL (MariaDB) storage for enrolled users and their face embeddings.

- users:      one row per person (crm_user_id is the key, also used for CRM lookups)
- embeddings: one row per enrolled photo (512-d float32 vector stored as BLOB)

The recognition gallery is built by averaging a user's photo embeddings
(see get_gallery). Connections are opened per-call (autocommit); at this scale
that's simpler than pooling, and the camera workers don't touch the DB directly
(the gallery is held in memory and reloaded only when enrollment changes).
"""
from __future__ import annotations

import os
import secrets
from typing import List, Optional, Tuple

import numpy as np
import pymysql
from pymysql.cursors import DictCursor


def _cfg() -> dict:
    return dict(
        host=os.environ.get("DB_HOST", "127.0.0.1"),
        port=int(os.environ.get("DB_PORT", "3306")),
        user=os.environ.get("DB_USER", "aicam"),
        password=os.environ.get("DB_PASS", ""),
        database=os.environ.get("DB_NAME", "aicam"),
        charset="utf8mb4",
        autocommit=True,
        cursorclass=DictCursor,
    )


def _connect() -> pymysql.connections.Connection:
    return pymysql.connect(**_cfg())


def init_db() -> None:
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                crm_user_id VARCHAR(64)  NOT NULL,
                name        VARCHAR(255) NOT NULL,
                created_at  DOUBLE       NOT NULL,
                PRIMARY KEY (crm_user_id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
        # personal self-service upload token (added defensively for existing DBs)
        cur.execute(
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS upload_token VARCHAR(64) NULL"
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS embeddings (
                id          BIGINT       NOT NULL AUTO_INCREMENT,
                crm_user_id VARCHAR(64)  NOT NULL,
                vec         BLOB         NOT NULL,
                dim         INT          NOT NULL,
                source      VARCHAR(512),
                created_at  DOUBLE       NOT NULL,
                PRIMARY KEY (id),
                KEY idx_emb_user (crm_user_id),
                CONSTRAINT fk_emb_user FOREIGN KEY (crm_user_id)
                    REFERENCES users(crm_user_id) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )


# ---- users ---------------------------------------------------------------
def add_user(crm_user_id: str, name: str) -> None:
    import time
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO users (crm_user_id, name, created_at) VALUES (%s, %s, %s) "
            "ON DUPLICATE KEY UPDATE name=VALUES(name)",
            (crm_user_id.strip(), name.strip(), time.time()),
        )


def get_user(crm_user_id: str) -> Optional[dict]:
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM users WHERE crm_user_id=%s", (crm_user_id,))
        return cur.fetchone()


def list_users() -> List[dict]:
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT u.crm_user_id, u.name, u.created_at,
                   COUNT(e.id) AS photo_count
            FROM users u
            LEFT JOIN embeddings e ON e.crm_user_id = u.crm_user_id
            GROUP BY u.crm_user_id, u.name, u.created_at
            ORDER BY u.name
            """
        )
        return list(cur.fetchall())


def get_or_create_token(crm_user_id: str) -> Optional[str]:
    """Return the user's self-service upload token, creating one if absent."""
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT upload_token FROM users WHERE crm_user_id=%s", (crm_user_id,))
        row = cur.fetchone()
        if not row:
            return None
        if row.get("upload_token"):
            return row["upload_token"]
        token = secrets.token_urlsafe(24)
        cur.execute("UPDATE users SET upload_token=%s WHERE crm_user_id=%s", (token, crm_user_id))
        return token


def get_user_by_token(token: str) -> Optional[dict]:
    if not token:
        return None
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM users WHERE upload_token=%s", (token,))
        return cur.fetchone()


def delete_user(crm_user_id: str) -> bool:
    with _connect() as conn, conn.cursor() as cur:
        n = cur.execute("DELETE FROM users WHERE crm_user_id=%s", (crm_user_id,))
        return n > 0


# ---- embeddings ----------------------------------------------------------
def add_embedding(crm_user_id: str, vec: np.ndarray, source: str = "") -> None:
    import time
    v = np.asarray(vec, dtype=np.float32)
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO embeddings (crm_user_id, vec, dim, source, created_at) "
            "VALUES (%s, %s, %s, %s, %s)",
            (crm_user_id, v.tobytes(), int(v.shape[0]), source, time.time()),
        )


def delete_embeddings(crm_user_id: str) -> int:
    with _connect() as conn, conn.cursor() as cur:
        return cur.execute("DELETE FROM embeddings WHERE crm_user_id=%s", (crm_user_id,))


def count_embeddings(crm_user_id: str) -> int:
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS c FROM embeddings WHERE crm_user_id=%s", (crm_user_id,))
        return cur.fetchone()["c"]


def get_gallery() -> List[Tuple[str, str, np.ndarray]]:
    """Return [(crm_user_id, name, averaged_normalized_embedding)] for users with >=1 photo."""
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT e.crm_user_id, u.name, e.vec, e.dim
            FROM embeddings e JOIN users u ON u.crm_user_id = e.crm_user_id
            """
        )
        rows = cur.fetchall()

    by_user: dict[str, dict] = {}
    for r in rows:
        vec = np.frombuffer(r["vec"], dtype=np.float32, count=r["dim"])
        slot = by_user.setdefault(r["crm_user_id"], {"name": r["name"], "vecs": []})
        slot["vecs"].append(vec)

    gallery: List[Tuple[str, str, np.ndarray]] = []
    for uid, slot in by_user.items():
        mean = np.mean(np.vstack(slot["vecs"]), axis=0)
        mean = mean / (np.linalg.norm(mean) + 1e-9)
        gallery.append((uid, slot["name"], mean.astype(np.float32)))
    return gallery
