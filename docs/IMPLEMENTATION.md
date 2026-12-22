# Implementation checklist

`[x]` built and covered by a passing test. `[~]` partly built. `[ ]` not started.

## Phase 1: foundation

- [x] Repository structure, conventions, setup and check scripts
- [x] FastAPI backend: configuration, structured errors, JSON logs, health checks
- [x] Database, migrations, and a test that models and migrations agree (SQLite)
- [~] PostgreSQL: SQL generation is tested, but nothing has run on a PostgreSQL server
- [x] Sign-in, rotating refresh tokens, sign-out, session list and revocation, lockout, rate limit
- [x] One-time password links for new accounts and resets
- [x] Password reset by email (built in Phase 11)
- [x] Four roles, editable permissions, protection against privilege escalation
- [x] User management and deactivation
- [x] Audit log with filters
- [x] Settings: organization name and timezone
- [x] Application shell, design system, and loading, error and empty states
- [x] Server monitoring: CPU, memory, GPU, storage, database

## Phase 2: camera infrastructure

- [x] Camera and group management, with encrypted source credentials
- [x] Uploaded video capture, looping or once
- [x] RTSP capture over TCP with a login, tested against a simulated camera
- [~] RTSP with a physical camera: not tested, none was available
- [x] Webcam capture: opened, measured and re-opened on this laptop's camera by hand; its pacing is
      covered by an automated test with a simulated device
- [x] HTTP motion JPEG capture, tested against a simulated camera
- [x] Separate vision process, restarted after a crash or a freeze
- [x] Reconnection, connection history, connection test with preview
- [x] Resolution and frame rate per camera
- [x] Live video over HTTP, status over WebSocket
- [x] Live Surveillance, Cameras and Camera Details pages; camera summary in the Command Center
- [x] Monitoring schedule per camera (built in Phase 4)

## Phase 3: core computer vision

- [x] YOLO detection on CUDA with CPU fallback, shared by all cameras; nine object types
- [x] Three model sizes, verified by checksum, chosen in System Settings
- [x] Per camera: on or off, types, minimum confidence and analysed frame rate
- [x] ByteTrack per camera, with occlusion handling, expiry and sessions
- [x] Track history with paths, filter and retention
- [x] Boxes, numbers, confidence, paths and counts over live video
- [x] Detector health and measured speed on the Observability page
- [~] Accuracy: checked on a photo and synthetic scenes only, not measured on surveillance footage

## Phase 4: security detection

- [x] Restricted and monitored zones, several per camera, drawn on the live picture with mouse or keyboard
- [x] Stay limits (loitering) based on time, which survive short interruptions
- [x] Boundaries with one or both directions
- [x] Schedules with overnight windows, weekdays and dated exceptions, per camera, zone or boundary
- [x] Events with an explanation, their known limitations, and the reason they ended
- [x] Snapshot and clip per event, including the seconds before it
- [x] Evidence access control, audit, checksum, retention and exemption from removal
- [x] Incidents: grouping, priority with a reason, status, assignment, notes, confirmation, history, filters
- [x] Alerts over WebSocket, in the application and on the live wall; missed ones are recovered
- [x] Browser notifications, tested with a simulated notification service of the browser
- [x] Email alerts, tested against a simulated mail server
- [~] Email through a real provider with TLS: not tested, no account was available
- [~] Accuracy of events on surveillance footage: detection and tracking are measured on public data in Phase 9; events need labelled footage
- [x] Creating an incident by hand (built in Phase 6)

## Phase 5: advanced vision

- [x] Pose estimation with 17 joints, two model sizes, skeletons on live video and on snapshots
- [x] Standing, walking, running, sitting and lying, shown live and smoothed over time
- [x] Rules for falls, running, no movement, unattended and removed items, with evidence clips
- [~] Sudden movement: works on constructed scenes; experimental, no real footage was available
- [~] Accuracy of falls: 2 of 2 found and no false alarm on four held-back clips, which is a very small test
- [x] Laptops and phones as new object types; who is with an item, shown live
- [x] Cross-camera suggestions with topology, walking time, colours, review and possible way
- [~] Accuracy of colours: AUROC 0.87 on MOT15 within one camera; between cameras not measured
- [x] Optional face recognition with consent, encryption, expiry, review and audit
- [~] Face accuracy: not measured. Tested with two people in one photo
- Fighting and aggression are not offered on purpose

## Phase 6: intelligence engine

- [x] Grouping by object, camera and rules across linked cameras, with the reason stored for each link
- [x] Correlation rules with types, scope, time and order; repeats told apart
- [x] Calculated priority with zone importance and type weights, shown part by part; people can override it
- [x] Interactive incident graph, usable with the keyboard
- [x] Unreachable cameras as events
- [x] Unusual movement per camera with a baseline set by a person, reasons and a measured false-report share
- [~] Accuracy of unusual movement: measured on simulated paths only
- [x] Judging events, reporting missed ones

## Phase 7: language features

- [x] Questions in English become visible, removable and validated filters: camera, zone or rule, type, date and
      time, status, severity, evidence, kind and number of object, words
- [x] The five example questions of the specification, each covered by a test
- [x] Ranking of incidents by their descriptions
- [~] Meaning beyond similar words (synonyms): not covered, no language model is installed
- [x] Investigator with summary, timeline, cameras, observations, rules, confidence, related incidents,
      evidence references and next steps; every statement names its records

## Phase 8: digital twin

- [x] Floor plans with a picture, several floors, camera positions, estimated views, areas, links between cameras
- [x] Live camera states, open incidents and events of the last day on the plan; cameras can be chosen there
- [x] Heatmaps of time spent, visits and time per visit; use of zones; people at the same time by hour of day;
      comparison with the period before
- [x] Totals instead of single tracks, with settings for period length, retention and smallest number of tracks
- [~] Exact spot of an event on the plan: events appear at the camera or at the area of their zone
- [ ] 3D view: a possible extension, as the specification says

## Phase 9: research lab

- [x] Datasets with versions, licence, checks of labels, separation of splits, statistics and checksums
- [x] Experiments for detection, pose models, tracking and unusual movement: queue, progress, cancel, repeat, export
- [x] Comparison on the same data; precision and recall curves; speed, processor, GPU and memory
- [x] Precision by operators' judgements, effect of another confidence limit, export for error analysis
- [x] Models with checksums and the history of changes
- [x] Real measurements on Penn-Fudan and MOT15 (see the architecture document)
- [~] Accuracy on footage of the own site: needs labelled footage of that site
- [~] Joint accuracy of pose models: only their boxes are measured, the datasets here have no joints
- [ ] Training of models in the application: left out on purpose, so nothing is retrained unnoticed

## Phase 10: enterprise operations

- [x] Command center with live counts, incidents, events, availability, severity, hours, movement and performance
- [x] Reports with comparison, printing and CSV export; analytics endpoints
- [x] History of the system, problems in words, grouped errors, state of tasks and queues, Prometheus format
- [x] Readiness fails when a task has stopped; the vision process restarts by itself
- [~] Prometheus format: checked by tests, not yet read by a Prometheus server
- [~] Errors of the vision process: in the log, not in the list

## Phase 11: production readiness

- [x] The complete workflow of the specification, 21 steps, as one browser test with a simulated network camera
- [x] Production start on Windows that restarts the API by itself
- [x] Load test for cameras and users; the lock-up it found is fixed and has a test
- [x] Hostile input to every endpoint; the error it found is fixed
- [x] Deployment guide with models, backup, security checklist and capacity
- [~] Docker files with PostgreSQL, HTTPS, Prometheus and Grafana: written and checked in parts, **never built or run**
- [~] PostgreSQL: the whole schema can be written as its SQL; no server was available
- [ ] Redis and MinIO: left out on purpose, see the deployment guide
- [ ] Security test by an outside expert

## Modules and phases

| Phase | Modules |
|---|---|
| 1 | 1 access control; first parts of 30 command center, 31 pages, 32 design |
| 2 | 2 cameras, 3 live surveillance |
| 3 | 4 detection, 5 tracking |
| 4 | 6 zones, 7 loitering, 8 boundaries, 9 schedules, 21 explanations, 24 evidence, 25 incidents, 26 alerts |
| 5 | 10 pose, 11 actions, 12 objects, 13 cross-camera, 14 faces |
| 6 | 15 event intelligence, 16 anomalies, 17 correlation, 18 priority |
| 7 | 19 search, 20 investigator |
| 8 | 22 digital twin, 23 heatmaps |
| 9 | 27 benchmarks, 28 feedback, 29 datasets |
| 10 | 30 command center (complete), 31 pages (complete) |
