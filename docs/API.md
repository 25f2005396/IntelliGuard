# API contracts

Base path `/api/v1`. Interactive reference: `http://localhost:8000/docs` (development only).

- Send `Authorization: Bearer <access token>`.
- Lists return `{"items": [], "total": 0, "page": 1, "page_size": 25}`; `page_size` is at most 100.
- Errors return `{"error": {"code", "message", "details", "request_id"}}`.
- `401` not signed in, `403` missing permission, `409` conflict, `422` invalid input, `429` rate limited.

## Implemented (Phase 1)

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
| `GET /health/live`, `/health/ready` (no base path) | Public |

## Planned

| Phase | Endpoints |
|---|---|
| 2 | `/cameras` CRUD, `/cameras/{id}/connect`, `/disconnect`, `/test`, `/stream`, `/camera-groups` |
| 3 | `/surveillance/status`, `/start`, `/stop`, `/models` |
| 4 | `/zones`, `/boundaries`, `/rules`, `/events`, `/incidents`, `/alerts`, `/evidence`, `/evidence/{id}/download` |
| 5 | `/identities` |
| 6 | `/intelligence/correlations`, `/analytics/anomalies` |
| 7 | `/intelligence/search`, `/intelligence/incidents/{id}/analysis` |
| 8 | `/floor-plans`, `/analytics/heatmaps` |
| 9 | `/datasets`, `/experiments`, `/feedback` |
| 10 | `/analytics/overview`, `/analytics/events`, `/analytics/cameras`, `/reports` |

## WebSocket (planned, Phase 2)

One connection at `/api/v1/ws`, authenticated by a short-lived single-use ticket rather than a token in
the URL. Clients subscribe to `camera.status`, `tracking`, `events`, `incidents`, `alerts` and `system`,
subject to permissions. Messages are `{"channel", "type", "at", "data"}` and never contain frames.
