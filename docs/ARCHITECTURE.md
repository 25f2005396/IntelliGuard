# IntelliGuard X: architecture

Status: all 11 phases are built. What is partly built or untested is marked in [IMPLEMENTATION.md](IMPLEMENTATION.md).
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
                                         one shared detector on the GPU
                                         last seconds of pictures, cut into evidence

Uploaded videos and evidence: filesystem
```

The browser sees a single origin, so the refresh cookie is first-party and CORS stays off.

### Profiles

| | Local (default) | Docker (not run yet) |
|---|---|---|
| Database | SQLite in WAL mode | PostgreSQL |
| Evidence | Filesystem | Volume |
| Access | This computer only | HTTPS through Caddy |
| Monitoring | Pages of the application | Also Prometheus and Grafana, if wanted |

Redis and MinIO are left out on purpose: see [DEPLOYMENT.md](DEPLOYMENT.md).

### From a picture to a decision

```mermaid
flowchart LR
  camera[Camera] --> capture[Capture thread]
  subgraph vision[Vision process]
    capture --> detect[YOLO: people and objects]
    detect --> track[ByteTrack: numbers]
    track --> joints[Joints and colours, if needed]
    capture --> buffer[Last seconds of pictures]
  end
  joints --> rules[Rules: zones, boundaries, stays, activities]
  subgraph api[API process]
    rules --> event[Event with reasons]
    event --> correlate[Correlation and priority]
    correlate --> incident[Incident]
    incident --> alert[Alert]
  end
  buffer --> evidence[Snapshot and clip]
  event --> evidence
  alert --> person[Person: checks, judges, resolves]
  evidence --> person
  person --> feedback[Judgements] --> lab[Research lab]
```

### Production

```mermaid
flowchart LR
  browser[Browser] -- HTTPS --> caddy[Caddy]
  caddy -- pages --> web[Next.js]
  caddy -- /api, video, live --> api[FastAPI]
  api -- pipes --> vision[Vision process]
  cameras[Cameras] --> vision
  api --> db[(PostgreSQL)]
  api --> files[(Files)]
  prometheus[Prometheus] -- token --> api
  grafana[Grafana] --> prometheus
```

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
  rules/        zones, boundaries, stays and schedules: pure functions, no database
  vision/       capture code and the message protocol, no database
  workers/      the vision process
```

Dependencies point one way: `api -> services -> models`. `vision` and `rules` import none of them.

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

## 7. Detection and tracking

```
capture thread -> newest picture -> detector (shared, batched) -> tracker (per camera)
     -> tracks -> WebSocket and history
         -> zones, boundaries, stays, schedules -> events -> incident -> alert
                                                          -> snapshot and clip
         -> joints (where needed) -> activities, items -> events
         -> clothing colours (linked cameras) -> suggested movements
         -> faces (optional, off by default)  -> possible enrolled people
     -> correlation and configurable priority                         
```

- **Detector.** `vision/detector.py` is the only file that uses Ultralytics. One thread serves all cameras
  in batches. A newer picture replaces one that is still waiting, so overload lowers the analysed frame
  rate and never adds delay. It loads with the first camera that needs it and unloads after a minute unused.
- **Fixed input shapes.** The GPU pauses for about 6 s at each new combination of batch size and picture
  shape. So pictures are fitted into 640x640, batches are filled up to 1, 4 or 8, and all are prepared
  while loading. This is why loading takes about 25 s.
- **Models.** `vision/models.py` lists the allowed files with their published checksums. Model files can
  run code when loaded, so any other file is refused.
- **Offline.** Ultralytics sends usage statistics to Google by default. That, its downloads and its package
  installs are switched off, and it gets its own settings folder. A test checks this.
- **Tracker.** ByteTrack, written here (`vision/tracker.py`). The Ultralytics version counts numbers in one
  global counter, which can repeat within a camera when several run. Weak detections (from 10%) continue a
  track but never start one. A hidden object keeps its number for 2 s.
- **Track numbers are not identities.** Someone who leaves and returns gets a new number, and so does
  everyone after a reconnection.
- **Boxes and pictures.** Boxes travel over the WebSocket with the capture time of their picture. The
  browser hides boxes more than a second older than the picture.
- **History.** One row per track with a thinned path, kept `IG_TRACK_RETENTION_DAYS` (7 days).

### Measured on this laptop

RTX 4050 Laptop, yolo26s, 960x720 video with four people and a bus, target 10 frames per second. The test
program ran on the same machine.

| Cameras | Analysed per camera | Picture to tracks, median / p95 | CPU | GPU |
|---|---|---|---|---|
| 1 | 10 fps | 65 / 80 ms | 37% | 25% |
| 4 | 10 fps | 123 / 160 ms | 52% | 28% |
| 8 | 9 fps | 162 / 205 ms | 50% | 37% |
| 16 | 5 fps | 149 / 192 ms | 39% | 37% |

The vision process used about 2 GB of memory. Detector alone, 8 pictures per batch: yolo26n 117, yolo26s
121 and yolo26m 75 pictures a second. On the processor, one picture at a time: yolo26n 11, yolo26s 5.
Starting GPU work takes about 40 ms per batch whatever its size, so the smallest model is not faster.

Accuracy on surveillance footage has **not** been measured. Phase 9 adds that with labelled data.

## 8. Rules, events and incidents

- **Where rules run.** In the API, on every track message, as pure code (`app/rules`). A changed zone
  applies at once and no camera restarts. The vision process knows nothing about rules.
- **Position.** The bottom centre of the box, taken as the feet. If the feet are outside the picture, the
  event says that the position is an estimate.
- **No flicker.** Entering or leaving counts after 0.3 s and two sightings. Someone who stays is one event,
  not one per picture; leaving fills in its end. All times are capture times, never frame counts.
- **Interruptions.** A person hidden for up to 5 s continues the same stay. A new track number that appears
  nearby inside the zone takes the stay over, and the event names both numbers.
- **Boundaries.** A crossing needs a real step over the line between its ends, more than 1% of the picture
  to each side. The same person crossing the same way again within 10 s is not repeated.
- **Schedules.** Local time in the configured timezone. A window that runs past midnight belongs to the day
  it starts on. Dates can be exceptions. Whoever is inside when a schedule begins is reported then.
- **Saving.** One writer thread stores events in order, then tells browsers. Messages are only hints: a
  client that was offline asks `/alerts/summary` and misses nothing.
- **Incidents.** An event joins an open incident that contains the same tracked object, or one on the same
  camera within 2 minutes (configurable). Otherwise it opens one. The reason is stored and shown.
- **Priority.** The highest severity among the events, as set by people on each zone. Detection confidence
  is shown but never used. The reason is stored as text.
- **Alerts.** Only for a new incident or a rising priority, so a busy zone does not flood anyone.
  Informational events never open an incident.
- **People decide.** Incidents start unconfirmed. Only a person can confirm one, and their name is recorded.

### Evidence

- Cameras with rules keep their last seconds in memory: JPEG, 960 pixels wide, at most 10 per second.
  Nothing is written to disk without an event.
- Each event gets an unmarked snapshot at once and a clip from 5 s before to 5 s after (configurable). The
  zone and box are drawn by the browser, so the original stays untouched. A SHA-256 checksum is stored.
- Clips are H.264 through Windows (about 1.5 s of work each). Elsewhere they are VP8, which takes 10 to
  25 s. Up to 40 clips wait; beyond that an event keeps only its snapshot and says so.
- Recording stops when less than 1 GB is free. Every gap is shown with its reason.
- Files are reachable only through the API with a permission. Views (once per 10 minutes and file) and
  downloads are audited. Browsers may not cache them.
- Evidence is removed after 30 days and events after 180, unless someone marks the incident to be kept.

### Measured on this laptop

Same setup as above, one zone per camera. The footage makes about five events per camera in ten seconds,
far more than a real site.

| Cameras | Picture to message, median / max | CPU without / with rules | Analysed | Complete evidence |
|---|---|---|---|---|
| 1 | 42 / 48 ms | 10 / 14% | 10 fps | 5 of 5 |
| 4 | 63 / 113 ms | 21 / 37% | 10 fps | 20 of 20 |
| 8 | 128 / 172 ms | 24 / 50% | 10 fps | 48 of 48, the last one 8 s later |

Including the confirmation time, an entry is reported about 0.3 to 0.4 s after it happens. The API and the
vision process together used 2.0 to 2.3 GB of memory. A 10 s clip of 960x720 takes about 6 MB, so 100
events a day need roughly 20 GB for 30 days.

## 8a. Activities, items, movements and faces

- **Joints.** A second shared model estimates 17 body joints, only for cameras where it is switched on or a
  rule needs it. It loads in the background, so detection goes on meanwhile.
- **Activities** (`rules/activity.py`). Standing, walking, running, sitting and lying come from the last
  seconds of movement, never from one picture, and change only after they have lasted. Speeds are in body
  heights per second, so no camera needs calibration. Pose models often find no joints on someone lying on
  the floor, so a low and wide outline counts too.
- **A fall** is a quick drop to a lying position that lasts for a second. Lying down slowly, or lying from the
  start, is not one. **Fighting is not offered**: movement rules cannot recognise it reliably.
- **Items** (`rules/items.py`). Bags, laptops and phones are followed by their place, because small things are
  often missed and get new numbers. An item is with whoever was close for longest. A place that is covered
  says nothing about the item.
- **Movements** (`services/association_service.py`). Only between cameras that an administrator linked, and
  within the walking time. Colours of upper and lower body are compared in memory and forgotten afterwards.
  Matches are suggestions with a score: nothing is merged, and alerts and priorities ignore them. Two small
  pictures are kept per suggestion, for as long as tracks.
- **Faces** (`services/identity_service.py`). Off by default. Someone is enrolled only with recorded consent and
  an end date. The portrait is read and discarded; the numbers are encrypted. Unknown faces are compared in
  memory and leave no record. A match shows as "maybe", goes only to people with `identities.view` and
  raises no alert. When consent ends, the face data is deleted within an hour. The audit log names nobody.

### Measured on this laptop

| What | Result |
|---|---|
| Falls, UR Fall Detection clips held back from tuning (2 falls, 2 daily activities) | 2 of 2 found, 0 false alarms. **Four clips are far too few for a rate** |
| Same clothing colours, MOT15 training footage, 178 people | AUROC 0.87. At the threshold used, 60% of true pairs and 9% of wrong pairs pass |
| Joints for 1 / 4 / 8 pictures at once (yolo26s-pose) | 18 / 27 / 46 ms, on top of 17 / 24 / 40 ms for detection |
| One face, on the processor | 48 ms, on its own thread |

The colour figures compare the same camera at different times. Between cameras with other light they will be
worse. Face accuracy was **not** measured: no labelled faces were available. Running, sudden movement and items
are tested on constructed scenes only.

## 9. Correlation, priority, unusual movement and feedback

- **Grouping** (`services/correlation_service.py`). An event joins an open incident for the first reason that
  fits: the same tracked object, the same camera within the time window, or a correlation rule for linked
  cameras. Every link is a row in `incident_relationships` with its reason in words. The same rule and object
  again shortly after is a *repeat* and adds nothing to the priority.
- **Correlation rules** (`rules/correlation.py`). An operator names two to five types of events, a scope, a time
  and optionally their order. When all have happened, the incident gets at least the chosen priority.
- **Priority** (`rules/priority.py`). A sum from 0 to 100: severity of the rule (0, 20, 40, 60, 80), importance of
  the zone (-10, 0, +10), weight of the event type (-40 to 40, set by an administrator), and 5 for each further
  type of event, at most 10. The strongest event counts. Every part is stored and shown. Detection confidence
  is not an input. A person can set the priority; the calculation then goes on beside it, and a rise still
  raises an alert.
- **Unreachable cameras** are events after 30 seconds. They join an incident of the same camera. Stopping a
  camera on purpose is not an event.
- **Unusual movement** (`rules/anomaly.py`). Each finished track becomes 13 numbers: time in view, speeds,
  distance, directness, turns, where it began and ended, others in view, and time of day. It is as unusual as
  its mean distance to the five most similar tracks of the baseline. Only a person sets a baseline, from
  tracks that led to no event, so nothing drifts unseen. Until then the camera says "calibrating". A quarter of
  the baseline is held back to measure how much normal movement would be reported. Time of day counts only
  when the baseline covers a whole day.
- **Feedback**. People judge events as right, wrong or needing review, and report missed ones. It is used to
  measure, and never changes a model or threshold by itself.

### Measured on this laptop

| What | Result |
|---|---|
| Unusual movement, **simulated** paths, baseline of 1000, limit 1% | 0.7% of normal paths reported; found 99% of fast, 100% of lingering and pacing, 89% of wrong-way and 100% of night-time ones |
| The same with an Isolation Forest, which was tried first | 1.1% reported; found 9%, 100%, 100%, 4% and 6% |
| Judging one track / learning a baseline of 5000 | 0.4 ms / 40 ms |
| Recording an event with grouping and priority | 7 ms in a new incident, 26 ms in one with 300 events |

Simulated paths are much tidier than real ones, so expect worse results at a real site. The page shows the
measured share for each camera and what people judged.

## 10. Search in plain language and the investigator

- **Search** (`rules/language.py`, `services/search_service.py`). A question in English becomes a validated
  `SearchFilters` object by fixed rules. Only that object reaches the database, through SQLAlchemy and the usual
  permission checks. The page shows every filter in words, and each can be removed.
- Names of cameras, zones and rules are recognised, also in similar form ("laboratory" for a zone called Lab).
  A place that does not exist is said, and nothing is searched, because results that ignore part of the
  question would mislead.
- "After 10 PM" without a date means every day from 22:00 to 06:00. A date like 05.12.2026 is day, month, year.
- Remaining words rank incidents by how similar parts of words are to titles, descriptions, notes and event
  texts (TF-IDF). This finds "unloading" for "unload", but not synonyms.
- **Investigator** (`services/investigation_service.py`). Builds summary, timeline, observations, rules, related
  incidents and next steps from records at the moment of asking. The schema refuses a statement without a
  source. Facts and interpretations are separate, and evidence appears only for people who may see it.
- **No language model is used.** None is installed here, and the requirements are met without one. One could
  later produce the same `SearchFilters` object, which would be validated in the same way.

### Measured on this laptop, with 100,000 events and 5,000 incidents in SQLite

| What | Time |
|---|---|
| Questions about events with a date or place | 57 to 107 ms |
| Questions about incidents or cameras over all events | 530 to 590 ms |
| Analysis of an incident with 20 events | 43 ms |

At most 50,000 records are looked through for one question; the page says so when that happens.

## 11. Digital twin and movement analytics

- **Floor plans** (`services/floor_service.py`). A PNG or JPEG is checked by its header, unpacked and drawn anew
  as a PNG of at most 3000 pixels a side, so metadata and anything hidden in the file are dropped. SVG and PDF
  are refused. The file lies in `storage/floor-plans`, the database holds only its key.
- A plan holds camera positions with an **estimated** view, and areas. An area can belong to a zone; events of
  that zone then appear at the area, all others at their camera. Positions inside a camera picture are not
  projected onto the plan, because that needs a measured calibration of each camera.
- The state on the map comes from the live connection (cameras) and from a request every 15 seconds and on
  every incident message (incidents, events).
- **Movement totals** (`rules/occupancy.py`, `services/movement_service.py`). Every five minutes, finished half
  hours are added up per camera: seconds and visits per cell of a 32 x 18 grid, people at the same time,
  use of each zone, and how long the camera was watching. Averages divide by the time watched, so an
  interruption does not look like an empty room. The current period is added up when asked for.
- Tracks are removed after 7 days, totals after 90. Totals hold no track numbers. With fewer than 5 tracks no
  heatmap is returned, because it would show the ways of single people. Lengths and limits are settings.
- Periods of 30 minutes fit all timezones with offsets of whole or half hours. For the few with quarters (such
  as Nepal), set `IG_ANALYTICS_MINUTES=15`.
- "Change from before" compares shares of all time spent, so a busier day is not mistaken for a change of place.
- A 3D view is not built. Positions, direction, view and reach are stored in a way that could feed one.

### Measured on this laptop with simulated tracks, one new person a minute

| What | Result |
|---|---|
| Adding up one half hour | 8 ms |
| Heatmap of 1, 7, 30, 90 days | 39, 59, 324, 456 ms |
| Size of one stored half hour | about 3.5 KB |

## 12. Research lab

- **Datasets** are folders below `storage/datasets`: YOLO labels for detection, MOTChallenge for tracking, JSON
  lines for movement. Registering one makes a version: every file is hashed and every label checked. The same
  picture in two splits, or a dataset without test data, is an error and cannot be used. Files are never changed.
- **Experiments** (`services/research_service.py`) wait in the database and run one at a time in their own
  process (`research/worker.py`), which gets no secrets and no database. It hashes the data again first, so a
  result always belongs to the registered version. Settings, seed, versions, code checksum and hardware are kept.
- **Measures** (`research/metrics.py`) are written from the published definitions of COCO, CLEAR MOT, IDF1 and
  HOTA, and tested on cases worked out by hand. They have not been compared with the official tools.
  Differences: no "crowd" or ignored regions, and no limit of 100 boxes for each picture.
- The lab compares only results with the same dataset version, split and selection.
- **Operator feedback** gives precision per type of event, and what another confidence limit would have kept.
  It never changes a setting or trains a model. The history of models in use comes from the audit log.
- Models are not trained here. A retrained model needs an entry in `vision/models.py` with its checksum.

### Measured on this laptop (RTX 4050, one picture at a time, no camera running)

Penn-Fudan, 124 test photos, 295 labelled people, lowest confidence 35%:

| Model | mAP50-95 | mAP50 | Precision | Recall | Latency, average and 95% | GPU memory |
|---|---|---|---|---|---|---|
| yolo26n | 86.5% | 97.2% | 70.2% | 99.7% | 18.4, 19.6 ms | 216 MB |
| yolo26s (in use) | 88.9% | 96.7% | 64.6% | 100% | 17.1, 17.7 ms | 390 MB |
| yolo26m | 89.2% | 95.9% | 61.5% | 100% | 18.5, 19.3 ms | 726 MB |
| yolo26s-pose | 86.4% | 95.1% | 75.7% | 98.0% | 18.4, 19.1 ms | not measured alone |

Precision is too low here: a look at six photos showed that the "false" boxes are real people whom the dataset does
not label, such as cyclists and people half hidden. These are easy, large people by day. YOLO may have seen
similar photos in training, so expect less on real cameras.

MOT15, seven test videos, 30,143 labelled boxes, yolo26s with ByteTrack:

| Pictures used | HOTA | IDF1 | MOTA | Identity switches | Precision | Recall |
|---|---|---|---|---|---|---|
| All | 46.6% | 60.6% | 43.7% | 217 | 69.7% | 78.5% |
| Every third | 46.0% | 59.2% | 46.6% | 235 | 74.1% | 75.2% |

Identities are therefore often lost in crowds and with moving cameras, which many of these videos have.

Unusual movement, 2,500 **simulated** test paths, 1% of normal ones may be reported:

| Approach | AUROC | Precision | Recall | False positive rate |
|---|---|---|---|---|
| Nearest neighbours (in use) | 99.8% | 97.7% | 94.8% | 0.55% |
| Isolation forest | 94.8% | 91.1% | 42.8% | 1.05% |

Simulated paths say which approach is better at such cases, not how well it works at a real site.

## 13. Command center, reports and observability

- **Command center.** `GET /analytics/overview` counts what is stored; the live connection says when to ask again.
  People in view come from the running tracks and are not stored.
- **Reports.** A period next to the same length of time before it. Printing uses its own colours; exports are CSV
  with formulas neutralised, and are written to the audit log.
- **Availability.** The share of the time in which a switched-on camera delivered pictures. Time without any
  reading for 150 seconds (server off) is not counted, neither as good nor as bad.
- **Telemetry.** Times of the last 5 minutes are kept in memory. A reading is saved every minute, so a restart
  loses at most one. "Picture to alert" runs from the time the picture was taken to the saved alert; the way to
  the browser is not included.
- **Problems.** Fixed limits (storage, memory, stopped tasks, cameras without pictures, slow alerts, full queues)
  become sentences on the start page, not only numbers.
- **Errors.** Grouped by place in the code. The vision process writes its own errors to the log; only its restarts
  are counted here.
- **Recovery.** The vision process is restarted after a crash. A stopped task in the API is not restarted: the
  server reports "not ready", so whatever runs it should restart it.
- **Limits.** Queues for camera history (10,000) and comparing people (200) drop when full. The queue of
  events has no limit, because losing an event is worse; above 500 waiting entries a warning appears.

### Measured on this laptop, with 100,000 events in 90 days and 10 cameras read every minute for 7 days

| Request | Median |
|---|---|
| Overview | 126 ms |
| Report over 1, 7, 30, 90 days | 0.14 s, 1.0 s, 1.6 s, 2.5 s |
| Export of 100,000 events (5.9 MB) | 2.8 s |
| Export of 20,000 incidents | 0.29 s |
| History of 30 days (few readings), status | 13 ms, 32 ms |

With one camera, two alerts were stored 69 and 79 ms after their pictures were taken.

## 14. Protection against overload and hostile input

- **Backpressure.** An endpoint runs on one of 40 threads and holds a database connection. The load test found that
  100 requests at once stopped the server: requests with a connection waited for a thread, while every thread
  waited for a connection. Now 24 are worked on at once and the pool has 40 connections, so neither can run out.
- **Slow readings are shared.** Graphics card readings are kept for one second, whoever asks.
- **Hostile input.** A test sends 15 hostile texts to every parameter and 9 broken bodies to every endpoint of the
  API. It found that dates at the ends of the calendar caused a server error; all times now have limits.
- **Password reset.** The mail thread looks up the account, so neither the answer nor its speed tells whether it
  exists. A request never cancels a link of an administrator.
- **Known weak points.** The content security policy does not limit scripts, because Next.js needs inline ones
  without a nonce. No outside expert has tested the application. `npm audit` reported nothing on 22 December 2026;
  the Python packages were not checked against a list of vulnerabilities.

Results of the load test are in [DEPLOYMENT.md](DEPLOYMENT.md).

## 15. Decisions

| # | Decision | Why | Trade-off |
|---|---|---|---|
| 1 | Synchronous SQLAlchemy | One session style for API, CLI and workers | Bounded by the thread pool |
| 2 | SQLite locally, PostgreSQL for production | Neither PostgreSQL nor Docker is installed here | Migrations must suit both; PostgreSQL execution is not yet tested |
| 3 | Access token in memory, refresh token in a cookie | Script injection cannot steal a lasting credential | One refresh call per page load |
| 4 | Permission catalogue in code, grants in the database | Code enforces known keys while administrators adjust roles | New keys need a sync, run at start-up |
| 5 | In-process rate limiter | One API process today | Must move to Redis before running several |
| 6 | Ignore `X-Forwarded-For` by default | Next.js forwards a client's own header unchanged, which allowed forged audit addresses | Until a reverse proxy is added, every user appears as `127.0.0.1` and shares one sign-in limit |
| 7 | Docker files are written but marked as untested | Docker is not installed here | They may need corrections on the first build |
| 8 | Sidebar lists only working pages | A dead link is a false claim | The app looks smaller than the plan |
| 9 | JPEG frames instead of WebRTC or HLS | Low delay, exact frame times for overlays, no media server | More bandwidth than H.264; revisit for remote sites |
| 10 | Pipes between API and vision process | No open port and no orphan process | Both run on one machine until Redis is added |
| 11 | Own ByteTrack instead of the library's | Correct numbers with several cameras, uneven frame rates, no AGPL code | We maintain it |
| 12 | Path stored as JSON in the track | One row per track instead of one per position | Paths cannot be filtered by position in SQL |
| 13 | Rules in the API, not in the vision process | Edits apply at once; the vision process needs no database | Every track message must pass through the API |
| 14 | Zones and boundaries are the rules; no separate rule table | Nothing to configure twice | Later rule types may need their own table |
| 15 | H.264 from Windows first, VP8 as fallback | 15 times faster on real footage, no new package | Two code paths; both are tested |
| 16 | Migrations switch SQLite foreign keys off and check them afterwards | SQLite changes a table by dropping it, which deleted every row that referred to it | None |
| 17 | Activities from joints and boxes with rules, not a trained action model | No labelled footage of this site; every result can be explained | Fewer activities; thresholds are general |
| 18 | YuNet (MIT) and SFace (Apache-2.0) instead of InsightFace | InsightFace weights are for non-commercial research only | Somewhat less accurate on turned faces |
| 19 | Colour histograms instead of a re-identification network | No extra model, 0.2 ms, easy to explain | Confuses people who dress alike |
| 20 | Nearest neighbours instead of an Isolation Forest for unusual movement | Found movement that differs in one way only, which the forest missed; no randomness | Keeps the numbers of up to 5000 tracks |
| 21 | Links between events carry a reason, not a score | They follow from rules, so a probability would be invented | None |
| 22 | Fixed rules instead of a language model for search and analysis | Works offline, always the same answer, cannot invent anything | Understands only the phrases it knows; English only |
| 23 | Movement is kept as totals per half hour | Long comparisons without long histories of people | Questions about single ways can be answered only for 7 days |
| 24 | Areas are linked to zones by hand | Needs no calibration of cameras | The map shows the area of an event, not the exact spot |
| 25 | Own measures instead of pycocotools and TrackEval | No compiler and no further packages needed | Small differences from published numbers are possible |
| 26 | Datasets stay in folders on the server | They are large, and licences often forbid passing them on | Someone with access to the server must copy them |
| 27 | Readings and errors in the own database, Prometheus optional | The pages work without further services | Only one reading a minute; no alarms outside the application |
| 28 | No Redis and no MinIO | Nothing would use them with one API process | One API process for each site, until several parts are changed |

## 16. Risks

| Risk | Impact | Response |
|---|---|---|
| Ultralytics YOLO is AGPL-3.0 | Distributing the application or offering it as a service means publishing its source or buying a licence | Accepted for research (22 December 2026). It sits behind one file; RT-DETR and YOLOX (Apache-2.0) are alternatives |
| Face data is sensitive personal data | Legal exposure in most countries | Off by default, consent with an end date, encrypted, deleted on withdrawal |
| C: is nearly full | Windows, installers and temp files may fail | Scripts keep project files on D:; free space on C: |
| 6 GB of GPU memory | Detector, pose and embeddings may not fit together | Load lazily, FP16, measure before adding cameras |
| Action recognition needs labelled data | Weak models give false alarms | Ship only classes with measured results; the rest stay experimental |
| Anomaly baselines need normal footage | No meaningful scores at first | A camera reports "calibrating" until it has a baseline |
| A tracker can lose or swap people in crowds | Missed or doubled events | Events state what is uncertain; people confirm incidents; Phase 9 measures it |
| Surveillance law and consent | Legal exposure | Retention limits, audit trail, no demographic or emotion inference |
| SQLite allows one writer | Contention from many cameras | Batch observation writes; PostgreSQL for larger sites |

## 17. Conventions

- Python: Ruff for lint and format, type hints, 100 columns. TypeScript: strict mode, ESLint.
- Every schema change is an Alembic migration that also downgrades. A test fails if models and
  migrations differ.
- Timestamps are stored in UTC, sent as ISO 8601 with an offset, and shown in the configured timezone.
- Errors are always `{"error": {"code", "message", "details", "request_id"}}`.
- Every state-changing action writes an audit entry in the same transaction.
- Commits use `type(scope): summary`. A checklist item is ticked only once its test passes.
