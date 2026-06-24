# Avyukta Vision — SOW Gap Analysis & Roadmap

**Document:** maps the current Avyukta Vision build against the *Intelligent CCTV
Surveillance & Emergency Response* SOW (v1.0), and lays out a realistic phased
plan to grow the POC toward it.
**As of:** 2026-06-15 · **Live system:** https://aicam.clouddialer.in

---

## 1. Honest framing (read this first)

The SOW describes a **system-integrator program**, not a single software product.
Roughly three different kinds of work are bundled in it:

1. **Software we can build** — AI analytics, command-center app, incident
   management, evidence, search, reporting, notifications, responder app, dispatch
   logic, APIs. *This is where our codebase grows.*
2. **Procurement & field integration** — cameras (thermal/PTZ/ANPR/body-worn),
   encoders, network, NVR/VMS, video wall, edge appliances, site surveys, cabling,
   command-center fit-out. *This is buy + install + integrate, not code.*
3. **Organizational / legal** — multi-agency MoUs, jurisdiction mapping, privacy
   approvals, evidence admissibility, SLAs, 24×7 ops staffing. *Partner/customer
   responsibility, but the software must support it.*

The current build is a **working seed of stream #1** — specifically the
"AI analytics → command center" slice, on one camera. That seed is real and
deployed, but it is a single-process POC. Getting to the SOW means (a) maturing
the analytics+command-center core into a multi-service platform and (b) adding
entirely new modules (CAD/dispatch, responder mobile, evidence chain-of-custody,
GIS, multi-channel notifications, integrations).

**Recommendation:** focus our software roadmap on the buildable core —
*analytics + command center + incident + evidence + notifications* — and treat
CAD, responder app, GIS, and agency integrations as sequenced workstreams that
plug into that core. Hardware/network/video-wall is a parallel procurement track.

---

## 2. What exists today (Phase 0 — done)

| Capability | Implementation |
|---|---|
| RTSP ingest | `src/rtsp_worker.py` — 1 camera, 1 fps, TCP, auto-reconnect |
| Person/face detection | `src/face_engine.py` — InsightFace `buffalo_l` (CPU) |
| Face → identity → CRM status overlay | `src/crm_client.py` + DB mapping |
| Live command-center-style UI | `web/dashboard.html` (WS push, annotated frames) |
| Admin enrollment (users + photos) | `web/admin.html` + `/api/users*` |
| Storage | MySQL `aicam` schema (`users`, `embeddings`) |
| Live state / snapshots / API | `src/api.py` (`/state`, `/snapshot`, `/ws`, `/healthz`) |
| Auth + transport security | nginx + Let's Encrypt TLS + HTTP basic-auth |

**Not yet present:** persisted events/alerts, incidents, recording/clips,
evidence, search, reporting, audit log, RBAC (only one shared login), GIS,
notifications, dispatch, mobile app, ANPR, any non-face analytics, camera-health
monitoring, multi-camera at scale, backup/DR.

---

## 3. Section-by-section gap analysis

Legend: ✅ Comply · 🟡 Partial · ❌ Gap

| SOW § | Area | Status | Current state → what's needed |
|---|---|---|---|
| 7.1 | Camera support | 🟡 | Generic RTSP works (1 cam). Need multi-cam at scale, ONVIF discovery, PTZ control, thermal/fisheye/ANPR handling. |
| 7.2 | Camera functions | 🟡 | Live view + snapshot only. Need multi-view, PTZ, recorded playback, export, bookmarking, map view. |
| 7.3 | Camera health | ❌ | No health monitoring. Need offline/signal-loss/tamper/obstruction/defocus/recording-failure detection + alerts. |
| 8.1 | Human detection/tracking | 🟡 | Person+face detection only. Need line-cross, intrusion/zone, loitering, fall, crowd, running, abandoned/removed object, PPE, multi-camera tracking. |
| 8.2 | Animal detection | ❌ | Add model classes + routing rules. |
| 8.3 | Vehicle detection/classification | ❌ | New detector: type/color/direction/speed, wrong-way, illegal-park, congestion, etc. |
| 8.4 | ANPR | ❌ | New subsystem: plate detect + OCR + watchlist/denylist + journey reconstruction + DB integration. |
| 8.5 | Suspicious activity | ❌ | Intrusion/perimeter/tamper/abandoned-object; some overlap with 8.1 once zones+rules exist. |
| 8.6 | Violence / public disorder | ❌ | Behaviour models (fight/crowd-violence); must use **neutral categories** (no community/identity inference). |
| 8.7 | Weapon/firearm | ❌ | Highest-priority detector; confidence display + mandatory human verify; **no autonomous use-of-force**. |
| 8.8 | Fire/smoke/explosion | ❌ | Video flame/smoke + thermal; must *supplement* certified fire systems, not replace. |
| 8.9 | Flood/environmental | ❌ | Water-level/visibility models + IoT sensor integration. |
| 8.10 | Accident detection | ❌ | Collision/overturn/fall + scene correlation. |
| 8.11 | Robbery/burglary/theft | ❌ | Correlation of intrusion+weapon+behaviour+panic-button + nearby-camera surfacing. |
| 8.12 | Healthcare/vulnerable | ❌ | Fall/wandering; avoid medical inference. |
| 8.13 | Industrial safety | 🟡 | PPE detection is reachable with current stack; rest is new. |
| 8.14 | Infrastructure protection | ❌ | Composition of above use-cases per site profile. |
| 9 | Alert classification matrix | ❌ | No alert entity yet. Need configurable priority matrix (P1–P4) driving notify/escalate/dispatch/UI. |
| 10 | Command center app | 🟡 | Live dashboard exists. Need alert queue, alert detail (pre/post clips, nearby cams, recommended action), operator actions, correlation/dedupe. |
| 11 | Incident workflow | ❌ | No incident entity/state machine (detect→verify→incident→dispatch→track→close). |
| 12 | Dispatch / nearest-authority | ❌ | New CAD engine: unit registry, location, jurisdiction, ETA, status model, override-with-reason. |
| 13 | Notification & escalation | ❌ | New service: push/SMS/voice/email/webhook + escalation rules + acknowledgment tracking. |
| 14 | Responder mobile app | ❌ | New Android/iOS app + backend: assignment, nav, live video, status, evidence upload, SOS, offline. |
| 15 | Playbooks / SOPs | ❌ | Config-driven SOP engine per incident type. |
| 16 | GIS / map | ❌ | Map layer: cameras, units, incidents, facilities, hazard zones, search. |
| 17 | Integrations | ❌ | API/webhook gateway to police/fire/EMS/ANPR DB/alarms/sensors/etc. (CRM integration is the one existing example.) |
| 18 | Evidence management | ❌ | Chain-of-custody, export with watermark+hash, approval, legal hold, redaction, access log. |
| 19 | Search & investigation | ❌ | Metadata + video search (time/camera/type/plate/attributes), timeline, journey reconstruction. |
| 20 | Reporting & dashboards | ❌ | Operational KPIs (alert/verify/dispatch/SLA), needs the event/incident data model first. |
| 21 | Cybersecurity | 🟡 | TLS + basic-auth + isolated DB. Need RBAC, MFA, SSO, secrets mgmt, audit logging, patching, pen-test, hardening. |
| 22 | Privacy/ethics/legal | 🟡 | **Critical:** SOW requires face recognition/biometrics **OFF by default, separately approved**. Our core is face recognition → need consent context, privacy-zone masking, retention, opt-in governance, audit. |
| 23 | AI governance | ❌ | Model registry/versioning, documented limits, confidence definitions, FP/FN reporting, "machine-generated" labeling, human-verify controls. |
| 24 | Non-functional (HA/perf/scale) | ❌ | Single process today. Need HA, defined latency targets, horizontal scale, NTP. |
| 25 | Storage & retention | ❌ | No video recording or retention tiers yet (only latest live snapshot). |
| 26 | Backup / DR / BC | ❌ | DB backups, evidence protection, failover, RTO/RPO. |
| 27–34 | Delivery / testing / training / support | ❌ | Process + documentation tracks; partially seeded by `README` + this doc. |

**Score (software scope):** roughly **1 area ✅, ~6 🟡, ~25 ❌** — i.e. a strong
single-feature POC against a broad multi-module platform. Expected at this stage.

---

## 4. Cross-cutting foundations to design NOW (avoid expensive rework)

These underpin almost every SOW section; building them early is high-leverage:

1. **Event/Alert/Incident data model** — the spine of §9–§20. Tables: `events`
   (raw detections), `alerts` (classified, prioritized), `incidents` (verified +
   workflow state), `audit_log` (every action). Everything else hangs off these.
2. **RBAC + audit logging** (§5, §21, §22) — role/permission model from the start;
   single shared login won't scale and breaks chain-of-custody.
3. **AI governance wrapper** (§22, §23) — every detector emits confidence + model
   version + "machine-generated" flag; analytics are toggleable per camera/zone;
   face recognition is an explicitly-gated, audited capability.
4. **Storage/object store for media** (§18, §25) — clips/snapshots/evidence to
   object storage (S3-compatible/MinIO) with hashes, not the app DB.
5. **Service boundaries** (§24) — split the monolith into: ingest workers,
   analytics workers, an event bus, the API/command-center, and notification —
   so analytics and cameras scale independently (GPU where needed).

---

## 5. Phased roadmap

Each phase builds on the existing FastAPI + MySQL + InsightFace + dashboard stack
and maps to the SOW's own delivery phases (§27).

### Phase 1 — Foundation hardening *(turn the POC into a platform)*
- Event/Alert data model + persistence; basic alert priority matrix (§9).
- Multi-camera ingest (channels 2–8) + **camera health** monitoring (§7.3).
- Continuous/event recording + pre/post-event clip capture (§7.2, §25).
- RBAC + audit log + per-user accounts (replace shared basic-auth) (§5, §21).
- AI governance wrapper (confidence, model version, machine-generated tag) (§23).
- *Outcome:* real alerts with evidence clips, multiple cameras, accountable users.

### Phase 2 — Command Center v1 *(operator workflow)*
- Alert queue + alert detail (live + pre/post clip, nearby cameras, recommended
  action) (§10.2).
- Operator actions: accept/reject/duplicate/recategorize/notes + mandatory reason
  for critical changes (§10.3).
- Incident entity + workflow state machine (§11).
- Correlation/deduplication of related alerts (§10.5).
- Operational reporting v1 (alert volumes, verify time, FP rate) (§20).
- *Outcome:* an operator can verify alerts → create/manage/close incidents.

### Phase 3 — Analytics expansion *(breadth of detection)*
- Zone/line/schedule engine → intrusion, line-cross, loitering, crowd (§8.1, §8.5).
- Vehicle detection + classification (§8.3); then **ANPR** subsystem (§8.4).
- Fire/smoke (video, + thermal/sensor where available) (§8.8).
- Weapon detection as a gated high-priority detector with mandatory verify (§8.7).
- Per-camera/zone/threshold configuration UI (§8 intro).
- *Outcome:* the system detects the priority use-cases, not just faces.

### Phase 4 — Incident Response *(notify, dispatch, respond)*
- Notification service: push/SMS/email/voice/webhook + escalation rules (§13).
- Dispatch/CAD: unit registry, nearest-authority recommendation, status model,
  override-with-reason (§12).
- Responder mobile app (assignment, nav, live video, status, evidence, SOS,
  offline) (§14).
- SOP/playbook engine per incident type (§15).
- *Outcome:* end-to-end detect → verify → dispatch → respond → close.

### Phase 5 — Evidence & Investigation
- Evidence chain-of-custody: export w/ watermark + hash, approval, legal hold,
  access log, expiring secure links (§18).
- Search & investigation: metadata + video search, timeline, journey
  reconstruction, redaction (§19).
- Retention tiers + automatic expiry + legal hold (§25).
- *Outcome:* legally defensible evidence handling and investigation.

### Phase 6 — Scale, integrations, assurance
- GIS/map module (§16); external integrations gateway (§17).
- HA/failover, performance/scale targets, NTP (§24); backup/DR with RTO/RPO (§26).
- Security hardening: MFA/SSO, secrets mgmt, pen-test, SBOM (§21).
- Field/analytics acceptance testing per §28–§30; training + docs per §31–§32.
- *Outcome:* production-grade, testable, supportable platform.

> **Sequencing note:** Phases 1–2 are prerequisites for everything else — they
> create the data spine and operator loop. Phases 3/4/5 can partly parallelize
> across teams once that spine exists.

---

## 6. Reality check on effort & dependencies

- **Hardware/network/video-wall/command-center fit-out** and **multi-agency
  integrations** are *not* code we write — they need procurement, site surveys,
  and customer/agency agreements (SOW §35 Customer Responsibilities). Plan them
  as a parallel track; the software just needs clean interfaces.
- **Analytics breadth** (§8) will need **GPU** compute and per-use-case field
  validation (§29) — accuracy is environment-dependent (angle/lighting/weather).
  Don't promise lab numbers.
- **Responder mobile app**, **CAD/dispatch**, and **evidence/chain-of-custody**
  are each effectively their own product; budget accordingly.
- **Governance is a gate, not a feature** (§22/§23): face recognition,
  biometrics, demographic inference must be off-by-default and approved. Designing
  for this now (consent, masking, audit, opt-in) is far cheaper than retrofitting.

---

## 7. Suggested immediate next step

Start **Phase 1, item 1: the Event/Alert/Incident data model + a real alert
pipeline.** It is the single highest-leverage piece — it converts today's
ephemeral "people in frame" into persisted, prioritized, auditable alerts that
every later module (command center, incidents, reporting, evidence) depends on.
It's also fully buildable on the current stack with no new hardware.
