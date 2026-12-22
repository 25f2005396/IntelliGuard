# IntelliGuard X

Adaptive AI surveillance and security intelligence platform, built in tested phases.

**Current state: All 11 phases, with open points.** Sign-in, roles, audit log, cameras, live monitoring, and detection and
tracking of people, vehicles and bags work. Zones, boundaries, stay limits and schedules turn them into
events with evidence, alerts and incidents. Falls, running, items left behind, possible movements between
cameras and optional face recognition work too. Related events are correlated into explained, prioritised
incidents, and unusual movement is found. Records can be searched in
plain English. Floor plans show what happens where, and
heatmaps show how busy places are. Models can be measured and compared on labelled data. The
command center, reports and health of the server come from stored records and live readings.
See [docs/IMPLEMENTATION.md](docs/IMPLEMENTATION.md) for exactly what works,
what works partly and what was not tested.

## Install

Needs Windows, Python 3.14, Node.js 24 and about 9 GB of disk space. An NVIDIA GPU is recommended; without
one, detection runs slowly on the processor. No Docker, database server or cloud account.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
powershell -ExecutionPolicy Bypass -File scripts\create-admin.ps1
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
```

Then open <http://localhost:3000>. API reference: <http://localhost:8000/docs>.

`setup.ps1` creates `backend\.env` with a random secret and a SQLite database in `storage\`. It keeps
package caches and temporary files in `.cache\`, off the system drive.

### Everyday use

`dev.ps1` is for changing the code. To use the application, run this instead. It is faster and restarts the API by
itself:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

For access from other computers, see [Deployment](docs/DEPLOYMENT.md).

## Test

```powershell
powershell -ExecutionPolicy Bypass -File scripts\check.ps1
```

Runs lint, type checks, backend tests, frontend unit tests, and browser tests against the real API with
a throwaway database. The browser tests use Microsoft Edge and ports 3100, 8100
and 8101. `frontend/e2e/acceptance.spec.ts` goes through the complete workflow, from a network camera to an
investigated and evaluated incident. `scripts\load_test.py` measures how many cameras and users a computer can serve.

## Everyday tasks

| Task | How |
|---|---|
| Add a user | Users, Add user. Pass on the one-time link so they can set their own password |
| Watch a camera | Cameras, Add camera, Test connection, then Start. Video appears under Live Surveillance |
| Update after pulling changes | Run `scripts\setup.ps1` again |
| Detect people | On by default for new cameras. Change types and confidence with Edit on the Cameras page |
| Report people in an area | Zones and Boundaries, choose the camera, Add zone, draw it on the picture |
| Report falls or items left behind | Activities, Add activity rule |
| Suggest where people went | Movements, Link cameras, with the time it takes to walk |
| Recognise enrolled people | Enrolled People, with their consent; then switch it on in System Settings and for the camera |
| See the site on a map | Digital Twin, Add floor plan, Edit layout |
| See how busy a place is | Movement Analytics |
| Find something that was recorded | Search, for example "people entering the lab after 10 PM" |
| Understand an incident | Incident Investigator, or Investigate on the page of the incident |
| Find unusual movement | Unusual Movement, Set baseline, after a few ordinary days |
| Combine events that belong together | Event Correlation, Add correlation rule |
| Compare models | In `backend`: `.venv\Scripts\python -m app.cli prepare-dataset simulated-movement`; then Dataset Management, Register dataset; then Model Evaluation Lab |
| Report only outside working hours | Schedules, Add schedule, then choose it in the zone or the camera |
| Handle an alert | Open it from the bell, check the evidence, then acknowledge, investigate and resolve |
| Get alerts by email | Set `IG_SMTP_HOST` and the options near it in `backend\.env`, then Your account, Notifications |
| Let Prometheus read the health | Set `IG_METRICS_TOKEN` in `backend\.env` and read `/metrics` with it as bearer token. Without it the address does not exist |
| Change how long evidence is kept | `IG_EVIDENCE_RETENTION_DAYS` (30) and `IG_EVENT_RETENTION_DAYS` (180) in `backend\.env` |
| Reset a password | Users, the row menu, Create password link. With a mail server, people can do it from the sign-in page |
| Locked out of every admin account | Run `scripts\create-admin.ps1` on the server |
| Change the database schema | Edit the models, then in `backend`: `.venv\Scripts\alembic revision --autogenerate -m "..."` |
| Configure the API | `backend\.env`; all options are in `backend\.env.example` |

## Documents

- [Deployment](docs/DEPLOYMENT.md): production, models, backup, security checklist and capacity
- [Architecture](docs/ARCHITECTURE.md): design, decisions, risks and conventions
- [Database](docs/DATABASE.md)
- [API](docs/API.md)
- [Implementation checklist](docs/IMPLEMENTATION.md)

## Responsible use

Use only where you are authorized to, with appropriate notice and a legal basis. The platform does not
infer emotion, demographics or criminal intent, and people confirm every incident.

## Licences of the models

Faces use YuNet (MIT) and SFace (Apache-2.0). Detection and joints use Ultralytics YOLO, which is AGPL-3.0. Distributing this application, or offering it as a
service, means publishing its source code or buying a licence from Ultralytics.
