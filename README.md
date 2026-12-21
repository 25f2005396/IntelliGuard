# IntelliGuard X

Adaptive AI surveillance and security intelligence platform, built in tested phases.

**Current state: Phases 1 and 2.** Sign-in, roles, user management, audit log, cameras (webcam, RTSP and
video files) and live monitoring work. There is no detection or other AI yet.
See [docs/IMPLEMENTATION.md](docs/IMPLEMENTATION.md) for exactly what works.

## Install

Needs Windows, Python 3.14 and Node.js 24. No Docker, database server or cloud account.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
powershell -ExecutionPolicy Bypass -File scripts\create-admin.ps1
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
```

Then open <http://localhost:3000>. API reference: <http://localhost:8000/docs>.

`setup.ps1` creates `backend\.env` with a random secret and a SQLite database in `storage\`. It keeps
package caches and temporary files in `.cache\`, off the system drive.

## Test

```powershell
powershell -ExecutionPolicy Bypass -File scripts\check.ps1
```

Runs lint, type checks, backend tests, frontend unit tests, and browser tests against the real API with
a throwaway database. The browser tests use Microsoft Edge and ports 3100 and 8100.

## Everyday tasks

| Task | How |
|---|---|
| Add a user | Users, Add user. Pass on the one-time link so they can set their own password |
| Watch a camera | Cameras, Add camera, Test connection, then Start. Video appears under Live Surveillance |
| Update after pulling changes | Run `scripts\setup.ps1` again |
| Reset a password | Users, the row menu, Create password link |
| Locked out of every admin account | Run `scripts\create-admin.ps1` on the server |
| Change the database schema | Edit the models, then in `backend`: `.venv\Scripts\alembic revision --autogenerate -m "..."` |
| Configure the API | `backend\.env`; all options are in `backend\.env.example` |

## Documents

- [Architecture](docs/ARCHITECTURE.md): design, decisions, risks and conventions
- [Database](docs/DATABASE.md)
- [API](docs/API.md)
- [Implementation checklist](docs/IMPLEMENTATION.md)

## Responsible use

Use only where you are authorized to, with appropriate notice and a legal basis. The platform does not
infer emotion, demographics or criminal intent, and people confirm every incident.
