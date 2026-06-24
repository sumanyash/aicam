# Avyukta Vision — CCTV Face → CRM Live Dashboard (Phase 1)

Real-time dashboard: pull DVR cameras over RTSP → detect & recognize enrolled
faces (InsightFace, CPU) → fetch each person's live CRM status → render an
annotated overlay + side panel.

## This server (important deviation from the brief)

The build brief assumed the **CentOS 7 / Python 3.6 dialer box** and recommended
Docker. **This machine is different**: Debian 12 (bookworm) with **Python
3.11.2** already installed. So we run **natively in a venv** — no Docker, no
Miniconda. (`Dockerfile` + `docker-compose.yml` are kept for portability only.)

- DVR is reachable **only via the public IP** `210.89.34.146` — the LAN address
  `192.168.0.15` is **not** routable from here.
- This server's egress IPs: IPv4 `159.195.37.102`, IPv6 `2a0a:4cc0:c1:7d57:…`.

## ✅ Status: live video VERIFIED end-to-end (2026-06-15)

Channel 1 streams successfully from this server. A live `928×576` frame from
"Reception Ground 1" was pulled with the correct burned-in timestamp, faces
detect+embed on CPU (6/6 on the InsightFace sample), the matcher self-matches at
distance 0.0, and `/state` / `/snapshot` / `/ws` all serve. See "Verified" below.

### DVR connection quirk (handled, not a blocker)

The DVR **refuses connections intermittently** — at startup the worker logged ~40
`Connection refused` over the first few minutes, then one open **succeeded** and
the stream has been **stable** since (ESTABLISHED socket, frames flowing ~1/s).
This is a connection/throttle limit (XiongMai "H264DVR" units cap concurrent RTSP
sessions and refuse extra/rapid connects), **not** an IP ban. A one-shot client
(`ffmpeg -i … -frames:v 1`) often fails because it gives up after one attempt;
`rtsp_worker.py`'s 3s reconnect loop punches through and is exactly what's needed.

Egress IPs of this server: IPv4 `159.195.37.102`, IPv6 `2a0a:4cc0:c1:7d57:…`.
If video ever stops connecting, it's likely the DVR's session limit — only one or
two RTSP clients at a time. Still recommended (security, §8): allow-list this IP
on the `:554` forward and change the DVR password.

### Camera-angle caveat (recognition)

Channel 1 is a **ceiling/fisheye top-down** cam: a person on the couch produced
**0 face detections even at det_score 0.15** because the face was occluded
(head down). Recognition will work best on a **face-height** camera or when
subjects face the lens (e.g. approaching the reception desk). Pick the
best-angled channel for the recognition POC.

### Verified

- buffalo_l downloads + runs on CPU; 6/6 faces on the bundled sample; embeddings L2-normalized; self-match distance 0.0, others ≥0.93 (threshold 0.45 separates cleanly).
- Live RTSP: ESTABLISHED `…→210.89.34.146:554`, `/snapshot/1` = real 928×576 reception frame, `ts` advancing ~1/s, auto-reconnect proven.
- API: `/` (dashboard 200), `/state`, `/healthz`, `/snapshot/{ch}`, `/ws` all OK.

## Live deployment

- **URL:** https://aicam.clouddialer.in  (dashboard `/`, admin `/admin`)
- **TLS:** Let's Encrypt via certbot, auto-renew (expires 2026-09-13).
- **nginx vhost:** `/etc/nginx/sites-available/aicam.clouddialer.in` → reverse-proxies
  to the app on `127.0.0.1:8088` (WebSocket-aware, 25M upload limit).
- **Auth:** HTTP basic-auth on all pages/APIs. Creds in `.env`
  (`DASHBOARD_USER`/`DASHBOARD_PASS`) — **change the defaults**.
- **App process:** currently run detached (`HOME=/root .venv/bin/python -m uvicorn
  src.api:app --host 127.0.0.1 --port 8088`). A systemd unit is prepared at
  `/etc/systemd/system/avyukta-vision.service` but **not yet enabled** (needs an
  approving operator) — enable for auto-start/restart:
  `systemctl enable --now avyukta-vision`.

## Run (local / dev)

```bash
./run.sh                      # creates venv on first run, starts API on :8088
```
First start downloads the InsightFace `buffalo_l` model (~300 MB) into
`~/.insightface` — warmup runs off the request path.

## Enroll a person

**Admin panel (`/admin`):** the page **auto-loads the full CRM roster** (all
employees from `user_details.php`, with profile photo, department and live
login status). The operator's only job is to **upload 3–5 face photos** per
person — the user is auto-created in our DB from CRM data on first upload, each
photo's largest face is embedded into MySQL, and the live gallery reloads
instantly. No manual name/ID entry.

**Bulk CLI (optional):** put photos in `enroll/<crm_user_id>/*.jpg`
(+ optional `name.txt`), then `.venv/bin/python -m src.enroll`.

## Data model (MySQL / MariaDB, schema `aicam`)

- `users(crm_user_id PK, name, created_at)` — the identity→CRM mapping.
- `embeddings(id, crm_user_id FK, vec BLOB, dim, source, created_at)` — one row
  per enrolled photo (512-d float32). The gallery averages a user's vectors.
- Credentials in `.env` (`DB_*`). Schema is isolated from the CRM databases.

## Endpoints

| Method | Path                          | Purpose                                   |
|--------|-------------------------------|-------------------------------------------|
| GET    | `/`                           | Dashboard (dark overlay UI)               |
| GET    | `/admin`                      | Admin panel (users + photo enrollment)    |
| GET    | `/state`                      | JSON, all cameras (detections + CRM)      |
| GET    | `/snapshot/{ch}`              | Latest annotated JPEG for a channel       |
| GET    | `/healthz`                    | Liveness + per-camera summary             |
| WS     | `/ws`                         | Pushes `/state` ~1×/sec                    |
| GET    | `/api/users`                  | List enrolled users + photo counts        |
| POST   | `/api/users`                  | Add/update user (`name`, `crm_user_id`)   |
| DELETE | `/api/users/{crm_user_id}`    | Delete user + photos + embeddings         |
| POST   | `/api/users/{id}/photos`      | Upload photo(s) → auto-enroll             |

## Layout

```
config.yaml          cameras, channels, intervals, thresholds
.env                 DVR + CRM + MySQL secrets + dashboard login (gitignored)
src/db.py            MySQL: users + embeddings, gallery builder
src/enroll.py        bulk import from enroll/<crm_user_id>/ into the DB
src/face_engine.py   InsightFace detect + embed + cosine matcher (DB gallery)
src/crm_client.py    check_user_status.php client, TTL-cached, tolerant parsing
src/rtsp_worker.py   per-camera capture (1 fps), annotate, merge CRM, reconnect
src/state.py         thread-safe live state (records + snapshots)
src/api.py           FastAPI app: dashboard, admin, /state, /snapshot, /ws
web/dashboard.html   single-file live UI
web/admin.html       single-file admin/enrollment UI
```

## CRM integration (VERIFIED 2026-06-15)

- **Roster:** `GET /api/user_details.php` → `{success, count, data:[...]}` — all 46
  employees (`user_id` like `AVY-1001`, `name`, `department`, `image`, …). The
  admin uses this. `crm_client.list_users()` keeps **only safe fields**.
  ⚠️ This endpoint also returns **plaintext password, salary, Aadhaar** — a
  serious CRM-side leak Yash should fix; we never store those.
- **Live status:** `GET /api/check_user_status.php?user_id=AVY-1001` →
  `{status, gif, profile_picture}`. Status vocabulary (now mapped in
  `crm_client.normalize()`): `not_logged_in` = off; otherwise `idle` / `calling`
  / `running` / `on_break` / `auto_break` / `lunch_dinner_break` / `tea_break` /
  `meeting_break` = logged in with that activity.
- We store the CRM `user_id` (e.g. `AVY-1001`) as the key linking face → status.

## Config knobs (`config.yaml`)

- `stream`: `0` main/HD (default here — sharper for small top-down faces), `1` sub.
- `sample_interval_sec`: frames processed/sec/camera (default 1.0).
- `match_threshold`: cosine **distance** cutoff for a known match (default 0.45; tune after enrollment).
- `min_det_score`: detector confidence floor (default 0.50).

## Open items (need Yash)

- [ ] CRM: a real **logged-in** `check_user_status.php` sample + auth requirement
      (only `crm_client.normalize()` needs editing to map the live fields).
- [ ] Enroll employees via `/admin` (name + CRM user_id + photos) — use a
      face-height camera; the Reception ceiling cam is poor for recognition.
- [ ] Confirm channel→location map vs the VMS device tree, then add channels 2–8.
- [ ] Decide whether to enable the systemd service (auto-start on boot/crash).
- [ ] Security: change the dashboard login from the defaults in `.env`; change the
      DVR password from `admin123`; restrict DVR `:554` to this server's IP.
```
