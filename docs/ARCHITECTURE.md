# IntelliGuard X: architecture

Status: Phases 1 and 2 are built. Sections marked **(planned)** are design, not code.
Progress is tracked in [IMPLEMENTATION.md](IMPLEMENTATION.md).

## 1. Target machine

Inspected 2026-12-22.

| Item | Found | Consequence |
|---|---|---|
| CPU | Ryzen 7 7435HS, 8 cores / 16 threads | Enough for several capture threads |
| GPU | RTX 4050 Laptop, 6 GB, about 1.3 GB used by the desktop | Budget about 4 GB for models: one shared detector, nano or small pose model |
| RAM | 23.7 GB, 6.5 GB free at inspection | Frame buffers must be bounded |
| Disk | **C: 1.4 GB free**, D: 146 GB free | Caches, temp files, venv, models and evidence all live on D: |
| Python | 3.14 only | `torch 2.14.1+cu126`, OpenCV, Ultralytics, Supervision, scikit-learn and ONNX Runtime publish 3.14 wheels |
| Node | 24 | Fine |
| Docker, PostgreSQL, Redis, FFmpeg | Not installed | Local profile uses SQLite and the filesystem |
| Camera | Integrated webcam | Usable for Phase 2 |

## 2. Principles

1. **Four distinct concepts, four records.** *Observation* (a tracked object was here), *detection event*
   (a configured rule fired), *anomaly* (statistically unusual) and *incident* (grouped for a human).
   Only an operator can confirm an incident. Nothing in the system expresses intent.
2. **A modular monolith plus one vision process.** No microservices.
3. **Persist, then notify.** Real-time messages are hints; the database is the truth, so a reconnecting
   client recovers by querying.
4. **Deterministic core.** Geometry, rules, correlation and priority are pure functions over timestamps,
   testable without a GPU.
5. **No invented data.** A missing capability is shown as missing.

## 3. Runtime topology

```
Browser ──> Next.js :3000 ──/api proxy──> FastAPI :8000 ──> SQLite | PostgreSQL
   HTTP: pages and API calls                  │  supervisor, live hubs, health history
   HTTP stream: video of all visible cameras  │
   WebSocket: status messages                 │ stdin: commands   stdout: status and frames
                                              v
                                       Vision process (no database, no secrets)
                                         one capture thread per camera
                                         one shared detector on the GPU (planned)

Uploaded videos and evidence (planned): filesystem | MinIO (planned)
```

The browser sees a single origin, so the refresh cookie is first-party and CORS stays off.

### Profiles

| | Local (default) | Production-oriented |
|---|---|---|
| Database | SQLite in WAL mode | PostgreSQL, with pgvector if semantic search earns it |
| Evidence (planned) | Filesystem | MinIO |
| Event bus | Pipes to the vision process | Redis pub/sub (planned) |
| Background jobs (planned) | In the vision process | Dramatiq on Redis |

## 4. Backend

```
backend/app/
  main.py       application factory, middleware, error handlers
  cli.py        create-admin, sync-permissions
  core/         config, security, permissions catalogue, errors, logging, rate limiting
  database/     engine, session, base types, migrations/
  models/       SQLAlchemy tables
  schemas/      request and response contracts
  services/     business logic: no HTTP, no FastAPI imports
  api/          dependencies and thin routes
  vision/       capture code and the message protocol, no database
  workers/      the vision process
```

Dependencies point one way: `api -> services -> models`. `vision` imports none of them.

Endpoints are synchronous `def` functions that FastAPI runs in its thread pool, so a slow query cannot
block the event loop. Inference never runs in the API process.

## 5. Authentication

| Token | Form | Lifetime | Where it lives |
|---|---|---|---|
| Access | HS256 JWT with user and session IDs | 15 min | Browser memory only |
| Refresh | `session_id.secret`, stored as SHA-256 | 7 days | `HttpOnly`, `SameSite=Strict` cookie |
| Password link | Random, single use, stored as SHA-256 | 24 h | Passed on by an administrator |

- Every request loads the user and session, so deactivation and revocation apply **immediately**.
- Refresh tokens rotate. Replaying an old one revokes the session. The immediately previous token is
  accepted for 10 s because two tabs can refresh at once.
- Passwords use Argon2id. Five failures lock an account for 5 minutes. Unknown accounts cost the same
  time to reject as known ones.
- An administrator never knows a user's password: creating an account yields a one-time setup link.
- Nobody can grant a role, or act on a user whose role holds permissions, beyond their own. The last
  active Super Administrator cannot be demoted or deactivated.

## 6. Cameras and live video

- **Vision process.** A plain subprocess that speaks length-prefixed messages over stdin and stdout.
  When the API dies its stdin closes and it exits, so no camera is left open. The API restarts it with
  growing delays after a crash or 15 s without a heartbeat, then resends the camera list. It starts with
  the first camera, not with the API.
- **Freshness.** Each stage keeps only the newest frame: capture, the pipe, the API hub and the browser.
  Slow parts skip frames, so delay does not build up. Frames are encoded only for sizes being watched.
- **One stream for all tiles.** Browsers allow about six connections per site, so one connection per
  camera would block a larger wall. `GET /surveillance/stream` carries every visible camera. Frames
  carry their capture time, which Phase 3 needs to line up boxes with pictures.
- **Access.** Video uses the normal `Authorization` header; the WebSocket receives the token as its first
  message. Neither puts it in a URL. Open connections are checked again every 10 s.
- **Credentials.** Encrypted with Fernet using a key derived from `IG_CREDENTIAL_KEY`, or `IG_SECRET_KEY`
  if unset. Clients see only scheme, host and port. Changing an address requires entering the password
  again; otherwise someone could send the saved password to a server of their own.
- **Errors.** Only codes leave the capture code, because FFmpeg messages can contain passwords.
- **Uploads.** Sent in 4 MB pieces, since the Next.js proxy silently cuts bodies at 10 MB. Files are
  accepted by content, not name: FFmpeg would also follow playlists that point at other files.
- **History.** One row for each status change and one a minute, kept for 7 days.

## 7. Vision pipeline (planned)

```
capture thread -> latest-frame slot -> scheduler -> detector (shared, batched)
     -> tracker (per camera) -> track history
         -> zones, boundaries, dwell, schedule -> detection events
         -> pose -> action windows            -> detection events
         -> feature aggregation               -> anomaly score
     -> correlation -> priority -> incident -> evidence -> persist -> notify
```

- **Backpressure:** as for live video. A slow GPU lowers analysis FPS and never builds a queue.
- **Time:** every frame carries a capture timestamp. Dwell and correlation use it, never frame counts.
- **Ground point:** bottom centre of the box. Zone changes need confirmation over a short interval so
  that box jitter on an edge does not generate events.
- **Video and metadata stay separate:** boxes go over the WebSocket with frame timestamps.
- **Evidence:** a bounded ring buffer of *encoded* JPEG frames provides the pre-event clip.

## 8. Correlation and priority (planned)

- Events join an incident when they share a camera and track, or fall in a configured zone and time
  window. The rule that joined them is stored on the relationship, so every grouping can be explained.
- Priority is a documented sum of zone importance, event type and combination weights. Detector
  confidence is shown next to it and is never an input to severity.
- Cross-camera matches are stored as scored candidates, never as merged identities.

## 9. Language features (planned)

Text becomes a validated Pydantic filter object, which runs through the same repository functions and
permission checks as the normal API. A model never writes SQL. A deterministic parser is the baseline,
so search works offline; an LLM provider is optional. Investigator output must cite record IDs, and
uncited claims are rejected.

## 10. Decisions

| # | Decision | Why | Trade-off |
|---|---|---|---|
| 1 | Synchronous SQLAlchemy | One session style for API, CLI and workers | Bounded by the thread pool |
| 2 | SQLite locally, PostgreSQL for production | Neither PostgreSQL nor Docker is installed here | Migrations must suit both; PostgreSQL execution is not yet tested |
| 3 | Access token in memory, refresh token in a cookie | Script injection cannot steal a lasting credential | One refresh call per page load |
| 4 | Permission catalogue in code, grants in the database | Code enforces known keys while administrators adjust roles | New keys need a sync, run at start-up |
| 5 | In-process rate limiter | One API process today | Must move to Redis before running several |
| 6 | Ignore `X-Forwarded-For` by default | Next.js forwards a client's own header unchanged, which allowed forged audit addresses | Until a reverse proxy is added, every user appears as `127.0.0.1` and shares one sign-in limit |
| 7 | No Docker files yet | They could not be run here, so could not be verified | Due in Phase 11 |
| 8 | Sidebar lists only working pages | A dead link is a false claim | The app looks smaller than the plan |
| 9 | JPEG frames instead of WebRTC or HLS | Low delay, exact frame times for overlays, no media server | More bandwidth than H.264; revisit for remote sites |
| 10 | Pipes between API and vision process | No open port and no orphan process | Both run on one machine until Redis is added |

## 11. Risks

| Risk | Impact | Response |
|---|---|---|
| Ultralytics YOLO is AGPL-3.0 | Closed commercial distribution needs a paid licence | Keep the detector behind an interface; evaluate RT-DETR or YOLOX (Apache-2.0) |
| InsightFace pretrained weights are for non-commercial research | Blocks commercial face recognition | Module stays optional and isolated; decide in Phase 5 |
| C: is nearly full | Windows, installers and temp files may fail | Scripts keep project files on D:; free space on C: |
| 6 GB of GPU memory | Detector, pose and embeddings may not fit together | Load lazily, FP16, measure before adding cameras |
| Action recognition needs labelled data | Weak models give false alarms | Ship only classes with measured results; the rest stay experimental |
| Anomaly baselines need normal footage | No meaningful scores at first | A camera reports "calibrating" until it has a baseline |
| Surveillance law and consent | Legal exposure | Retention limits, audit trail, no demographic or emotion inference |
| SQLite allows one writer | Contention from many cameras | Batch observation writes; PostgreSQL for larger sites |

## 12. Conventions

- Python: Ruff for lint and format, type hints, 100 columns. TypeScript: strict mode, ESLint.
- Every schema change is an Alembic migration that also downgrades. A test fails if models and
  migrations differ.
- Timestamps are stored in UTC, sent as ISO 8601 with an offset, and shown in the configured timezone.
- Errors are always `{"error": {"code", "message", "details", "request_id"}}`.
- Every state-changing action writes an audit entry in the same transaction.
- Commits use `type(scope): summary`. A checklist item is ticked only once its test passes.
