"""Measures how many cameras and users this computer can serve, with a throwaway server.

    backend\\.venv\\Scripts\\python scripts\\load_test.py --cameras 1 4 8 16 --users 10 50 100

Cameras are looping videos of a street with people, analysed by the real detector 10 times a second.
Users ask for the pages of an operator again and again without a pause, each with a live connection.
One such user causes far more load than a person. Uses ports 8100 and 8101, like the browser tests.
"""

import argparse
import asyncio
import contextlib
import json
import os
import signal
import statistics
import subprocess
import sys
import time
from pathlib import Path

import httpx
import websockets

ROOT = Path(__file__).resolve().parents[1]
API = "http://127.0.0.1:8100"
PAGES = (
    "/analytics/overview",
    "/incidents?status=open&page_size=5",
    "/events?page_size=25",
    "/alerts/summary",
    "/cameras?page_size=100",
    "/system/status",
)


def percentile(values: list[float], share: float) -> float:
    return sorted(values)[min(len(values) - 1, int(share * len(values)))]


def start_server() -> subprocess.Popen[bytes]:
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    server = subprocess.Popen(
        [sys.executable, str(ROOT / "frontend" / "e2e" / "server.py")],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    )
    for _ in range(120):
        try:
            if httpx.get(f"{API}/health/ready").status_code == 200:
                return server
        except httpx.HTTPError:
            pass
        if server.poll() is not None:
            break
        time.sleep(0.5)
    sys.exit("The server did not start. Are ports 8100 and 8101 free?")


def sign_in() -> str:
    account = json.loads((ROOT / "frontend" / "e2e" / "account.json").read_text())
    body = {"identifier": account["username"], "password": account["password"]}
    return (
        httpx.post(f"{API}/api/v1/auth/login", json=body).raise_for_status().json()["access_token"]
    )


def add_cameras(client: httpx.Client, count: int) -> list[str]:
    def post(path: str, **body: object) -> dict:
        return client.post(path, **body).raise_for_status().json()

    data = (ROOT / ".cache" / "e2e" / "street.avi").read_bytes()
    size = 4 * 1024 * 1024
    ids = []
    for number in range(count):
        # Each camera needs a video of its own.
        upload = post("/videos/uploads")["upload_id"]
        for offset in range(0, len(data), size):
            client.put(
                f"/videos/uploads/{upload}",
                params={"offset": offset},
                content=data[offset : offset + size],
            ).raise_for_status()
        video = post("/videos", json={"upload_id": upload, "filename": "street.avi"})["id"]
        source = {"kind": "video", "video_id": video, "loop": True}
        camera = {"name": f"Load {number + 1}", "source": source, "target_fps": 10}
        ids.append(post("/cameras", json=camera)["id"])
    # A zone over the lower picture, so that rules, evidence and alerts work as well.
    for camera_id in ids:
        zone = {
            "name": f"Zone {camera_id[:4]}",
            "camera_id": camera_id,
            "kind": "restricted",
            "polygon": [[0.02, 0.6], [0.3, 0.6], [0.3, 0.98], [0.02, 0.98]],
        }
        answer = client.post("/zones", json=zone)
        if answer.is_error:
            sys.exit(f"No zone could be added: {answer.text}")
    return ids


def measure_cameras(client: httpx.Client, ids: list[str], counts: list[int]) -> None:
    print(
        "| Cameras | Online | Analysed / s | Skipped / s | Batch | Delay | CPU | GPU | Alert, 95% |"
    )
    print("|---|---|---|---|---|---|---|---|---|")
    running = 0
    for count in counts:
        for camera_id in ids[running:count]:
            client.post(f"/cameras/{camera_id}/connect").raise_for_status()
        running = count
        time.sleep(25 if count == counts[0] else 12)  # The first time, the model loads.
        seen = []
        for _ in range(8):
            seen.append(client.get("/system/status").raise_for_status().json())
            time.sleep(1)
        cameras = client.get("/cameras", params={"page_size": 100}).json()["items"]
        delays = [d for c in cameras if (d := c["live"]["detection_delay_ms"]) is not None]

        def middle(*path: str, seen: list[dict] = seen) -> float:
            values = []
            for value in seen:
                for key in path:
                    value = value[key]
                values.append(value or 0)
            return statistics.median(values)

        gpu = statistics.median(
            s["gpus"][0]["utilization_percent"] if s["gpus"] else 0 for s in seen
        )
        detector = ("vision", "detector")
        print(
            f"| {count} | {seen[-1]['cameras_online']} "
            f"| {middle(*detector, 'frames_per_second'):.0f} "
            f"| {middle(*detector, 'skipped_per_second'):.0f} "
            f"| {middle(*detector, 'inference_ms'):.0f} ms "
            f"| {statistics.median(delays) if delays else 0:.0f} ms "
            f"| {middle('cpu_percent'):.0f}% | {gpu:.0f}% "
            f"| {seen[-1]['alerts']['p95_ms'] or 0:.0f} ms |",
            flush=True,
        )


async def read_all(socket: websockets.ClientConnection) -> None:
    """A client that does not read is disconnected on purpose."""
    with contextlib.suppress(websockets.ConnectionClosed):
        async for _ in socket:
            pass


async def measure_users(token: str, counts: list[int], seconds: float) -> None:
    print("\n| Users | Requests / s | Median | 95% | Longest | Failed | Live connections |")
    print("|---|---|---|---|---|---|---|")
    headers = {"Authorization": f"Bearer {token}"}
    limits = httpx.Limits(max_connections=None)
    for count in counts:
        times: list[float] = []
        failed = 0
        end = time.monotonic() + seconds
        sockets, readers = [], []
        for _ in range(count):
            socket = await websockets.connect(f"{API.replace('http', 'ws')}/api/v1/ws")
            await socket.send(json.dumps({"token": token}))
            sockets.append(socket)
            readers.append(asyncio.create_task(read_all(socket)))

        async def user(
            client: httpx.AsyncClient, first: int, end: float = end, times: list[float] = times
        ) -> None:
            nonlocal failed
            turn = first
            while time.monotonic() < end:
                started = time.perf_counter()
                try:
                    answer = await client.get(f"/api/v1{PAGES[turn % len(PAGES)]}")
                    failed += answer.status_code != 200
                except httpx.HTTPError:
                    failed += 1
                times.append((time.perf_counter() - started) * 1000)
                turn += 1

        async with httpx.AsyncClient(
            base_url=API, headers=headers, limits=limits, timeout=60
        ) as client:
            await asyncio.gather(*(user(client, i) for i in range(count)))
        alive = 0
        for socket in sockets:
            alive += socket.close_code is None
            await socket.close()
        await asyncio.gather(*readers)
        print(
            f"| {count} | {len(times) / seconds:.0f} | {statistics.median(times):.0f} ms "
            f"| {percentile(times, 0.95):.0f} ms | {max(times):.0f} ms | {failed} "
            f"| {alive} of {count} |",
            flush=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure cameras and users")
    parser.add_argument("--cameras", type=int, nargs="*", default=[1, 4, 8, 16])
    parser.add_argument("--users", type=int, nargs="*", default=[10, 50, 100])
    parser.add_argument("--seconds", type=float, default=8)
    options = parser.parse_args()
    server = start_server()
    try:
        token = sign_in()
        headers = {"Authorization": f"Bearer {token}"}
        with httpx.Client(base_url=f"{API}/api/v1", headers=headers, timeout=60) as client:
            if options.cameras:
                ids = add_cameras(client, max(options.cameras))
                measure_cameras(client, ids, sorted(options.cameras))
        if options.users:
            asyncio.run(measure_users(token, sorted(options.users), options.seconds))
    finally:
        if sys.platform == "win32":
            os.kill(server.pid, signal.CTRL_BREAK_EVENT)
        else:
            server.terminate()
        try:
            server.wait(20)
        except subprocess.TimeoutExpired:
            server.kill()


if __name__ == "__main__":
    main()
