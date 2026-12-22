# API contracts

Base path `/api/v1`. Interactive reference: `http://localhost:8000/docs` (development only).

- Send `Authorization: Bearer <access token>`.
- Lists return `{"items": [], "total": 0, "page": 1, "page_size": 25}`; `page_size` is at most 100.
- Errors return `{"error": {"code", "message", "details", "request_id"}}`.
- `401` not signed in, `403` missing permission, `409` conflict, `422` invalid input, `429` rate limited.

## Implemented (all phases)

| Method and path | Requires |
|---|---|
| `POST /auth/login`, `/auth/refresh`, `/auth/logout` | Credentials or refresh cookie |
| `GET /auth/me` | Signed in |
| `POST /auth/change-password` | Signed in |
| `POST /auth/set-password` | One-time link token |
| `GET /auth/options`, `POST /auth/forgot-password` | Public. The answer does not tell whether the account exists. At most 3 links an hour for each account |
| `GET /auth/sessions`, `DELETE /auth/sessions/{id}` | Signed in, own sessions |
| `GET /users`, `GET /users/{id}` | `users.read` |
| `POST /users`, `PATCH /users/{id}` | `users.manage` |
| `POST /users/{id}/password-link`, `/users/{id}/revoke-sessions` | `users.manage` |
| `GET /roles`, `GET /permissions` | `users.read` |
| `PUT /roles/{id}/permissions` | `roles.manage` |
| `GET /settings`, `GET /settings/timezones`, `PATCH /settings` | `settings.read`, `settings.manage` |
| `GET /audit-logs` | `audit.read` |
| `GET /system/status`, `GET /system/history?hours=` (up to 720), `GET /system/errors` | `system.read` |
| `DELETE /system/errors` | `settings.manage` |
| `GET /cameras/{id}/tracks?class_name=` | `cameras.view` |
| `GET /models` | `settings.read` |
| `GET /cameras`, `/cameras/{id}`, `/cameras/{id}/history`, `/camera-groups` | `cameras.view` |
| `POST /cameras/{id}/connect`, `/cameras/{id}/disconnect` | `cameras.control` |
| `POST /cameras`, `PUT` and `DELETE /cameras/{id}`, `POST /cameras/test` | `cameras.manage` |
| `POST /camera-groups`, `PUT` and `DELETE /camera-groups/{id}` | `cameras.manage` |
| `POST /videos/uploads`, `PUT /videos/uploads/{id}?offset=`, `POST /videos` | `cameras.manage` |
| `GET /surveillance/status`, `GET /surveillance/stream` | `cameras.view` |
| `POST /surveillance/start`, `/surveillance/stop` | `cameras.control` |
| `GET /zones?camera_id=`, `/boundaries?camera_id=`, `/schedules` | `cameras.view` |
| `POST /zones`, `PUT` and `DELETE /zones/{id}`; the same for `/boundaries`, `/activity-rules` and `/schedules` | `zones.manage` |
| `GET /events`, `/events/{id}` | `incidents.view`; evidence is listed only with `evidence.view` |
| `GET /alerts`, `/alerts/summary` | `incidents.view` |
| `POST /alerts/{id}/acknowledge` | `incidents.manage` |
| `GET /incidents`, `/incidents/{id}` | `incidents.view` |
| `PATCH /incidents/{id}/status`, `POST /incidents/{id}/notes`, `/incidents/{id}/confirm`, `PUT /incidents/{id}/assignee`, `GET /incidents/assignees` | `incidents.manage` |
| `GET /evidence`, `/evidence/{id}`, `/evidence/{id}/content` | `evidence.view` |
| `GET /evidence/{id}/download`, `PUT /incidents/{id}/keep-evidence` | `evidence.manage` |
| `PUT /auth/preferences` | Signed in |
| `GET /activity-rules?camera_id=`, `GET /camera-links` | `cameras.view` |
| `POST /camera-links`, `PUT` and `DELETE /camera-links/{id}` | `cameras.manage` |
| `GET /associations`, `/associations/{id}/sequence`, `/associations/{id}/pictures/from` and `/to` | `evidence.view` |
| `PUT /associations/{id}/review` | `incidents.manage` and `evidence.view` |
| `GET /identities`, `GET /identity-sightings`, `PUT /identity-sightings/{id}/review` | `identities.view` |
| `POST /identities`, `PUT` and `DELETE /identities/{id}`, `POST` and `DELETE /identities/{id}/portraits` | `identities.manage` |
| `POST /incidents`, `PUT /incidents/{id}/priority` (null returns to the calculated one) | `incidents.manage` |
| `GET /intelligence/correlations?incident_id=`, `GET /correlation-rules` | `incidents.view` |
| `GET /floor-plans`, `GET /floor-plans/{id}/picture`, `GET /floor-plans/{id}/state` | `cameras.view`; state needs `incidents.view` |
| `POST /floor-plans`, `PUT`, `DELETE /floor-plans/{id}`, `PUT /floor-plans/{id}/layout`, `PUT /floor-plans/{id}/picture` with a PNG or JPEG as body | `cameras.manage` |
| `GET /analytics/heatmaps` with `camera_id`, `since`, `until`, `subject`, `compare` | `analytics.view` |
| `POST /intelligence/search` with `text`, or `filters` from an earlier answer; `GET /intelligence/incidents/{id}/analysis` | `incidents.view`; evidence only with `evidence.view` |
| `POST /correlation-rules`, `PUT` and `DELETE /correlation-rules/{id}` | `zones.manage` |
| `GET /analytics/anomalies` | `incidents.view` |
| `PUT /analytics/anomalies/{camera_id}`, `POST /analytics/anomalies/{camera_id}/calibrate` | `zones.manage` |
| `GET /feedback` | `incidents.view` |
| `PUT /events/{id}/feedback`, `POST /feedback/missed` | `incidents.manage` |
| `GET /health/live`, `/health/ready` (no base path) | Public. Ready answers 503 without a database or when a background task has stopped |
| `GET /metrics` (no base path) | Bearer `IG_METRICS_TOKEN`. 404 when none is set |
| `GET /analytics/overview` | `analytics.view`; incidents and events only with `incidents.view` |
| `GET /analytics/events` with `since`, `until`, `camera_id` | `analytics.view` and `incidents.view` |
| `GET /analytics/cameras` with `since`, `until` | `analytics.view` and `cameras.view` |
| `GET /reports/summary`, `GET /reports/export?table=events,incidents or cameras` | `analytics.view`, `incidents.view` and `cameras.view` |
| `GET /datasets`, `GET /experiments`, `GET /experiments/{id}`, `GET /experiments/export` | `research.view` |
| `GET /datasets/folders`, `POST /datasets`, `PATCH, DELETE /datasets/{id}` | `research.manage` |
| `POST /experiments`, `POST /experiments/{id}/repeat`, `POST /experiments/{id}/cancel`, `DELETE /experiments/{id}` | `research.manage` |
| `GET /research/models`, `GET /research/feedback` | `research.view` |
| `GET /research/feedback/export` | `research.manage` |

## Limits

At most 24 requests are worked on at once. Others wait up to 15 seconds, then get 503 with the code `busy` and
`Retry-After`. Times must lie between the years 1970 and 9000.

## Live video

`GET /surveillance/stream?cameras=<id>,<id>&variant=preview|full` never ends. Its body is a sequence of
messages: header length and payload length (4 bytes each, big endian), a JSON header, then a JPEG.

```json
{"camera_id": "...", "variant": "preview", "sequence": 42, "captured_at": 1798000000.25, "width": 640, "height": 360}
```

`{"type": "ping"}` with no image keeps the connection alive. `preview` is at most 640 pixels wide.

## WebSocket

Connect to `/api/v1/ws` and send `{"token": "<access token>"}` within 5 seconds. Close code `4401` means
not signed in or no longer allowed; `1013` means the client was too slow and should reconnect.

Messages are `{"channel", "type", "at", "data"}`. Channel `camera.status` sends one `snapshot` and then
`update` messages. Channel `detector.status` reports the shared detector.

Send `{"watch": ["<camera id>"]}` (at most 16) to receive `camera.tracks` for these cameras. Only the
newest message of each camera is kept for a slow client. `box` is x1, y1, x2, y2 as fractions of the
picture, and `captured_at` equals that of the video frame:

```json
{"camera_id": "...", "session_id": "...", "captured_at": 1798000000.25,
 "tracks": [{"number": 3, "class_name": "person", "confidence": 0.91, "box": [0.1, 0.2, 0.2, 0.8], "first_seen": 1797999990.1}]}
```

A track may also have `pose` (17 joints: x, y, confidence), `activity`, `with_person` (for items) and, only for
people with `identities.view`, `name`. The channel `associations` announces suggested movements.

Channel `camera.people` sends `{"camera_id", "people"}` when the number of people in a picture changes, at most
once a second, and `null` when the camera stops.

Channels `events`, `incidents` and `alerts` say that something changed, and go only to people with
`incidents.view`. They hold IDs, except `alerts`, which carries the whole alert. After connecting, ask
`GET /alerts/summary` for what was missed.

## Incident status

`new` → `acknowledged` → `investigating` → `resolved` or `false_positive`. Steps may be skipped. A closed
incident can be reopened, which returns it to `investigating`. Anything else gives `409`.
