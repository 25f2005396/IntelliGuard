# Deployment

| Way | For | Tested |
|---|---|---|
| `scripts\dev.ps1` | Developing | Yes |
| `scripts\start.ps1` | One Windows computer, used at that computer | Yes: start, sign-in, restart after the API was killed, stop |
| Docker Compose | A server, used from other computers over HTTPS | **No.** Docker was not available. Only the parts listed below were checked |

## One Windows computer

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
powershell -ExecutionPolicy Bypass -File scripts\create-admin.ps1
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

`start.ps1` builds the pages, runs the API in production mode and starts it again when it stops or is no
longer ready. It listens on this computer only, because sign-in cookies need HTTPS everywhere else.
To start it with Windows, add it to the Task Scheduler.

## A server with Docker

Needs Docker with Compose 2.24 or newer, about 15 GB of disk space and, for more than one or two cameras,
an NVIDIA GPU with the NVIDIA Container Toolkit.

1. Copy `deploy/.env.example` to `deploy/.env` and fill in every empty value. Set `IG_DOMAIN` to the name of
   the server. Keep a copy of the file in a safe place: without `IG_CREDENTIAL_KEY`, stored camera
   passwords and enrolled faces cannot be read.
2. Build and start:

   ```sh
   docker compose --env-file deploy/.env up -d --build
   # with a GPU
   docker compose --env-file deploy/.env -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
   # with Prometheus and Grafana (http://localhost:3001 on the server)
   docker compose --env-file deploy/.env --profile monitoring up -d
   ```

3. Download the models once, and create the first administrator:

   ```sh
   docker compose --env-file deploy/.env exec api python -m app.cli download-model all
   docker compose --env-file deploy/.env exec -it api python -m app.cli create-admin
   docker compose --env-file deploy/.env restart api
   ```

4. Open `https://<IG_DOMAIN>`. For `localhost` the browser warns, because Caddy signs that certificate itself.

What was checked without Docker: the schema can be written as PostgreSQL SQL; the settings in the compose file
exist and are accepted; the copied files exist; only the proxy and, on the server itself, Grafana have open
ports; the page server runs from the standalone build; the metrics that Grafana and the alert rules ask for
exist. **Not** checked: that the images build, that the Linux packages install, and that PostgreSQL accepts
every query. Try it on a test server first.

### Differences on Linux

- Clips are saved as VP8 (WebM) instead of H.264, because the H.264 encoder used here belongs to Windows.
- Webcams need `devices: ["/dev/video0:/dev/video0"]` for the service `api`. Network cameras need nothing.

### Why there is no Redis and no MinIO

The specification names both for production. They are left out, because nothing would use them:
one API process holds the cameras, live connections and sign-in limits in its memory, and evidence lies in a
volume behind the same access checks. Containers without a use would only add risk. They become necessary for
several API processes or servers. Then these parts must change: `core/rate_limit.py`, the hubs in
`services/runtime.py`, the pipes of `services/vision_supervisor.py`, and the storage of evidence.
**Do not start several API processes before that.**

## Models

| File | Use | Licence |
|---|---|---|
| `yolo26n/s/m.pt` | Detection. `s` is the default | AGPL-3.0 |
| `yolo26n-pose.pt`, `yolo26s-pose.pt` | Joints, for falls and activities | AGPL-3.0 |
| `face_detection_yunet_2023mar.onnx` | Finding faces, optional | MIT |
| `face_recognition_sface_2021dec.onnx` | Comparing faces, optional | Apache-2.0 |

`setup.ps1` downloads all of them. For a single one, in `backend`:
`.venv\Scripts\python -m app.cli download-model yolo26s`. Checksums are compared after the download. Without
internet access, copy the folder `models` from another computer.

## Security checklist

- Use HTTPS for every access from another computer. The API refuses to start in production without secure cookies.
- Reach the API only through the proxy. In the container it trusts the address that the proxy reports.
- Put cameras into their own network, and give the server the only access to it.
- Encrypt the disk: evidence files are protected by access checks, not encrypted by the application.
- Set the retention times to what your legal basis allows, and put up notices.
- Read the audit log regularly.

## Backup

Stop the application, then copy `storage` (or the volumes `database` and `files`) and the file with the secrets.
Keep the two apart. To restore, put both back and start: migrations run by themselves with Docker and `start.ps1`.
Evidence in backups outlives its retention time, so delete old backups too.

## Update

Make a backup, get the new version, then run `setup.ps1` and `start.ps1`, or the `docker compose ... up -d --build`
line. To go back, restore the backup with the old version.

## Monitoring

- `/health/live`: the process answers. `/health/ready`: the database answers and every background task runs.
- `/metrics` for Prometheus, only with `IG_METRICS_TOKEN`. The proxy does not pass it on.
- Rules in `deploy/alerts.yml`: server down, task stopped, cameras offline, storage almost full, slow alerts,
  repeated restarts. Prometheus shows them; to be notified, connect an Alertmanager.

## Capacity

Measure your own hardware. This never touches your data; it needs the browser test ports 8100 and 8101 free:

```powershell
backend\.venv\Scripts\python scripts\load_test.py --cameras 1 4 8 16 --users 10 50 100 200
```

On the development laptop (Ryzen 7 7435HS, RTX 4050 with 6 GB), looping 960 × 720 videos, yolo26s, 10 pictures a
second wanted from each camera, zones and evidence switched on, no joints or faces:

| Cameras | Analysed / s | Skipped / s | Batch | Delay | CPU | GPU | Picture to alert, 95% |
|---|---|---|---|---|---|---|---|
| 1 | 10 | 0 | 34 ms | 38 ms | 13% | 12% | 69 ms |
| 4 | 40 | 0 | 30 ms | 40 ms | 23% | 31% | 98 ms |
| 8 | 80 | 0 | 35 ms | 58 ms | 36% | 44% | 105 ms |
| 16 | 126 | 34 | 59 ms | 119 ms | 44% | 56% | 191 ms |

So 8 such cameras ran at the full rate, and 16 with about 8 pictures a second each. Real cameras send larger
pictures, over a network, and joints or faces take more time.

Users who ask for pages without any pause, each with a live connection, while 4 cameras run:

| Users | Requests / s | Median | 95% | Failed | Live connections kept |
|---|---|---|---|---|---|
| 10 | 84 | 0.10 s | 0.21 s | 0 | 10 |
| 50 | 63 | 0.60 s | 2.1 s | 0 | 50 |
| 100 | 47 | 1.6 s | 5.2 s | 0 | 100 |
| 200 | 54 | 3.9 s | 8.4 s | 0 | 200 |

The limit is about 50 to 80 requests a second for the whole server. A person causes far fewer than such a user.
