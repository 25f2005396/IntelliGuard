# API contracts

Base path `/api/v1`. Interactive reference: `http://localhost:8000/docs` (development only).

- Send `Authorization: Bearer <access token>`.
- Lists return `{"items": [], "total": 0, "page": 1, "page_size": 25}`; `page_size` is at most 100.
- Errors return `{"error": {"code", "message", "details", "request_id"}}`.
- `401` not signed in, `403` missing permission, `409` conflict, `422` invalid input, `429` rate limited.

## Implemented (Phases 1 and 2)

| Method and path | Requires |
|---|---|
| `POST /auth/login`, `/auth/refresh`, `/auth/logout` | Credentials or refresh cookie |
| `GET /auth/me` | Signed in |
| `POST /auth/change-password` | Signed in |
| `POST /auth/set-password` | One-time link token |
| `GET /auth/sessions`, `DELETE /auth/sessions/{id}` | Signed in, own sessions |
| `GET /users`, `GET /users/{id}` | `users.read` |
| `POST /users`, `PATCH /users/{id}` | `users.manage` |
| `POST /users/{id}/password-link`, `/users/{id}/revoke-sessions` | `users.manage` |
| `GET /roles`, `GET /permissions` | `users.read` |
| `PUT /roles/{id}/permissions` | `roles.manage` |
| `GET /settings`, `GET /settings/timezones`, `PATCH /settings` | `settings.read`, `settings.manage` |
| `GET /audit-logs` | `audit.read` |
| `GET /system/status` | `system.read` |
| `GET /cameras`, `/cameras/{id}`, `/cameras/{id}/history`, `/camera-groups` | `cameras.view` |
| `POST /cameras/{id}/connect`, `/cameras/{id}/disconnect` | `cameras.control` |
| `POST /cameras`, `PUT` and `DELETE /cameras/{id}`, `POST /cameras/test` | `cameras.manage` |
| `POST /camera-groups`, `PUT` and `DELETE /camera-groups/{id}` | `cameras.manage` |
| `POST /videos/uploads`, `PUT /videos/uploads/{id}?offset=`, `POST /videos` | `cameras.manage` |
| `GET /surveillance/status`, `GET /surveillance/stream` | `cameras.view` |
| `POST /surveillance/start`, `/surveillance/stop` | `cameras.control` |
| `GET /health/live`, `/health/ready` (no base path) | Public |

## Planned

| Phase | Endpoints |
|---|---|
| 3 | `/models` |
| 4 | `/zones`, `/boundaries`, `/rules`, `/events`, `/incidents`, `/alerts`, `/evidence`, `/evidence/{id}/download` |
| 5 | `/identities` |
| 6 | `/intelligence/correlations`, `/analytics/anomalies` |
| 7 | `/intelligence/search`, `/intelligence/incidents/{id}/analysis` |
| 8 | `/floor-plans`, `/analytics/heatmaps` |
| 9 | `/datasets`, `/experiments`, `/feedback` |
| 10 | `/analytics/overview`, `/analytics/events`, `/analytics/cameras`, `/reports` |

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
`update` messages. Tracking, events, incidents, alerts and system channels are planned.
