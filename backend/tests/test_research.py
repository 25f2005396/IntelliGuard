"""Datasets, experiments and quality measurements."""

import csv
import io
import json
import shutil
import time
import uuid
import zipfile

import cv2
import numpy as np
import pytest
from PIL import Image

from app.core.config import get_settings
from app.database.base import utcnow
from app.database.session import new_session
from app.models import DetectionEvent, Experiment
from app.research import datasets, imports, worker
from app.services import research_service
from app.vision.tracker import Detection
from tests.test_cameras import wait_for
from tests.test_security import Scene, add_zone, camera  # noqa: F401


def picture(path, seed=0, size=(200, 100)):
    path.parent.mkdir(parents=True, exist_ok=True)
    noise = np.random.default_rng(seed).integers(0, 255, (size[1], size[0], 3), np.uint8)
    cv2.imencode(".png", noise)[1].tofile(path)


@pytest.fixture
def photos(tmp_path):
    """Two test pictures with a person in the left half, one of them with a second one."""
    folder = tmp_path / "photos"
    for n in range(2):
        picture(folder / "images" / "test" / f"{n}.png", n)
        rows = ["0 0.25 0.5 0.5 1.0"] + (["0 0.75 0.5 0.5 1.0"] if n else [])
        label = folder / "labels" / "test" / f"{n}.txt"
        label.parent.mkdir(parents=True, exist_ok=True)
        label.write_text("\n".join(rows))
    (folder / "classes.txt").write_text("person\n")
    return folder


@pytest.fixture
def video(tmp_path):
    """One person who walks to the right for ten pictures."""
    folder = tmp_path / "walks"
    sequence = folder / "test" / "Hall-1"
    rows = []
    for n in range(1, 11):
        picture(sequence / "img1" / f"{n:06d}.png", n)
        rows.append(f"{n},4,{n * 5},10,40,80,1,-1,-1,-1")
    (sequence / "gt").mkdir()
    (sequence / "gt" / "gt.txt").write_text("\n".join(rows))
    (sequence / "seqinfo.ini").write_text(
        "[Sequence]\nname=Hall-1\nimDir=img1\nframeRate=10\nseqLength=10\nimExt=.png\n"
    )
    return folder


def texts(result):
    return " ".join(p["text"] for p in result["problems"])


# Checking


def test_a_good_dataset_is_counted(photos, video):
    result = datasets.inspect(photos)
    assert (result["kind"], result["errors"], result["warnings"]) == ("detection", 0, 0)
    assert result["statistics"]["splits"]["test"] == {
        "items": 2,
        "annotations": 3,
        "classes": {"person": 3},
        "without_objects": 0,
    }
    result = datasets.inspect(video)
    assert (result["kind"], result["errors"]) == ("tracking", 0), texts(result)
    assert result["statistics"]["splits"]["test"]["sequences"][0]["objects"] == 1


def test_training_and_test_pictures_must_not_be_the_same(photos):
    target = photos / "images" / "train" / "copy.png"
    target.parent.mkdir()
    shutil.copy(photos / "images" / "test" / "0.png", target)
    result = datasets.inspect(photos)
    assert result["errors"] == 1 and "in more than one split" in texts(result)


@pytest.mark.parametrize(
    ("row", "text"),
    [
        ("0 0.5 0.5 0.2", "a class and four numbers"),
        ("0 a b c d", "could not convert"),
        ("7 0.5 0.5 0.2 0.2", "no class number 7"),
        ("0 0.9 0.5 0.5 0.2", "outside the picture"),
        ("0 0.5 0.5 0 0.2", "empty"),
    ],
)
def test_wrong_labels_are_found(photos, row, text):
    (photos / "labels" / "test" / "0.txt").write_text(row)
    result = datasets.inspect(photos)
    assert result["errors"] == 1 and text in texts(result)


def test_other_problems(photos, video, tmp_path):
    shutil.rmtree(photos / "images" / "test")
    result = datasets.inspect(photos)
    assert "no test data" in texts(result) and "2 label files in test have no" in texts(result)
    (video / "test" / "Hall-1" / "img1" / "000003.png").unlink()
    assert "9 of 10 pictures" in texts(datasets.inspect(video))
    assert datasets.inspect(tmp_path / "walks" / "test")["errors"] == 1
    (photos / "classes.txt").write_text("unicorn\n")
    assert "None of the classes" in texts(datasets.inspect(photos))


def test_the_checksum_changes_with_names_and_contents(photos):
    before, _ = datasets.checksum(photos)
    assert datasets.checksum(photos)[0] == before
    label = photos / "labels" / "test" / "0.txt"
    label.rename(label.with_name("9.txt"))
    renamed, _ = datasets.checksum(photos)
    label.with_name("9.txt").write_text("")
    assert len({before, renamed, datasets.checksum(photos)[0]}) == 3


def test_penn_fudan_is_converted(tmp_path):
    data = io.BytesIO()
    Image.new("RGB", (100, 50)).save(data, "PNG")
    archive = tmp_path / "a.zip"
    with zipfile.ZipFile(archive, "w") as file:
        for n in range(12):
            file.writestr(f"PennFudanPed/PNGImages/P{n}.png", data.getvalue() + bytes([n]))
            text = "Bounding box ... (Xmin, Ymin) - (Xmax, Ymax) : (11, 6) - (30, 45)"
            file.writestr(f"PennFudanPed/Annotation/P{n}.txt", text)
        file.writestr("PennFudanPed/PNGImages/../../evil.png", b"x")
    assert imports.penn_fudan(archive, tmp_path / "out") == 12
    assert not (tmp_path / "evil.png").exists()
    result = datasets.inspect(tmp_path / "out")
    assert result["errors"] == 0 and result["statistics"]["splits"]["val"]["items"] > 0
    label = next((tmp_path / "out" / "labels").glob("*/P1.txt"))
    assert datasets.read_label(label) == [(0, 0.2, 0.5, 0.2, 0.8)]
    with pytest.raises(ValueError, match="not empty"):
        imports.penn_fudan(archive, tmp_path / "out")


# Measuring


class FakeDetector:
    """Finds a person in the left half, whatever the picture shows."""

    device = "test"

    def __init__(self):
        self.calls = 0

    def detect(self, frames):
        self.calls += 1
        height, width = frames[0].shape[:2]
        return [[Detection(np.array([0, 0, width / 2, height], float), 0.9, "person")]]


class Following(FakeDetector):
    def detect(self, frames):
        self.calls += 1
        x = self.calls * 5
        return [[Detection(np.array([x, 10, x + 40, 90], float), 0.9, "person")]]


def job(folder, kind, **config):
    base = {"split": "test", "model": "yolo26n", "confidence": 0.3, "limit": 0, "seed": 1}
    return {
        "op": "measure",
        "kind": kind,
        "folder": str(folder),
        "checksum": datasets.checksum(folder)[0],
        "config": base | config,
    }


def test_detection_is_measured_against_the_labels(photos, monkeypatch):
    monkeypatch.setattr(worker, "_detector", lambda *_: FakeDetector())
    result = worker.run(job(photos, "detection"))
    found = result["metrics"]
    assert (found["items"], found["objects"], found["precision"]) == (2, 3, 1)
    assert found["recall"] == pytest.approx(2 / 3) and found["fps"] > 0
    assert result["environment"]["device"] == "test" and "numpy" in result["environment"]
    assert worker.run(job(photos, "detection", limit=1))["metrics"]["items"] == 1


def test_tracking_is_measured_against_the_labels(video, monkeypatch):
    monkeypatch.setattr(worker, "_detector", lambda *_: Following())
    found = worker.run(job(video, "tracking", frame_step=1))["metrics"]
    assert found["items"] == 10 and found["id_switches"] == 0
    # A track counts from its second picture on.
    assert found["mota"] == pytest.approx(0.9)


def test_changed_files_are_not_measured(photos):
    old = job(photos, "detection")
    (photos / "labels" / "test" / "0.txt").write_text("")
    with pytest.raises(worker.JobError, match="changed"):
        worker.run(old)


# Through the API


@pytest.fixture
def movement(admin):
    """The simulated dataset, registered and checked by the real background process."""
    folder = get_settings().storage_dir / "datasets" / "walks"
    imports.simulated_movement(folder)
    body = {"name": "Walks", "folder": "walks", "license": "Own simulation"}
    response = admin("POST", "/datasets", json=body)
    assert response.status_code == 201, response.text
    wait_for(lambda: admin("GET", "/datasets").json()[0]["status"] != "checking", 30)
    (dataset,) = admin("GET", "/datasets").json()
    assert dataset["status"] == "ready", dataset
    return dataset


def finished(api, experiment_id):
    path = f"/experiments/{experiment_id}"
    wait_for(lambda: api("GET", path).json()["status"] not in ("queued", "running"), 40)
    return api("GET", path).json()


def test_an_experiment_from_start_to_export(admin, movement):
    assert movement["version"] == 1 and movement["statistics"]["splits"]["test"]["items"] == 2500
    body = {"name": "Nearest", "dataset_id": movement["id"], "limit": 500}
    first = finished(admin, admin("POST", "/experiments", json=body).json()["id"])
    assert first["status"] == "done", first["error"]
    assert first["metrics"]["auroc"] > 0.95 and first["metrics"]["items"] == 500
    assert first["environment"]["code"] and first["dataset_checksum"] == movement["checksum"]
    assert first["curve"] and {r["name"] for r in first["rows"]} >= {"normal", "fast"}
    again = finished(admin, admin("POST", f"/experiments/{first['id']}/repeat").json()["id"])
    assert again["repeat_of"] == first["id"] and again["differs"] == []

    query = {"ids": [first["id"]], "format": "csv"}
    response = admin("GET", "/experiments/export", params=query)
    assert "attachment" in response.headers["content-disposition"]
    (row,) = csv.DictReader(io.StringIO(response.text))
    assert row["name"] == "Nearest" and float(row["metrics.auroc"]) == first["metrics"]["auroc"]
    both = json.loads(admin("GET", "/experiments/export", params={"format": "json"}).text)
    assert len(both) == 2 and both[0]["config"]["seed"] == 1

    assert admin("DELETE", f"/datasets/{movement['id']}").status_code == 409
    for item in (again, first):
        assert admin("DELETE", f"/experiments/{item['id']}").status_code == 204
    assert admin("DELETE", f"/datasets/{movement['id']}").status_code == 204
    assert (get_settings().storage_dir / "datasets" / "walks" / "test.jsonl").exists()


def test_a_dataset_that_mixes_data_cannot_be_used(admin):
    folder = get_settings().storage_dir / "datasets" / "mixed"
    imports.simulated_movement(folder)
    test = (folder / "test.jsonl").read_text().splitlines()
    with (folder / "train.jsonl").open("a") as file:
        file.write(test[0] + "\n")
    body = {"name": "Mixed", "folder": "mixed", "license": "None"}
    dataset = admin("POST", "/datasets", json=body).json()
    wait_for(lambda: admin("GET", "/datasets").json()[0]["status"] != "checking", 30)
    (checked,) = admin("GET", "/datasets").json()
    assert checked["status"] == "invalid" and "more than one split" in str(checked["problems"])
    body = {"name": "x", "dataset_id": dataset["id"]}
    assert admin("POST", "/experiments", json=body).status_code == 409
    second = admin("POST", "/datasets", json={"name": "Mixed", "folder": "mixed", "license": "-"})
    assert second.json()["version"] == 2


@pytest.mark.parametrize("folder", ["../..", "..", "C:", "a/b", "missing", ""])
def test_only_folders_below_the_dataset_folder(admin, folder):
    body = {"name": "x", "folder": folder, "license": "x"}
    assert admin("POST", "/datasets", json=body).status_code == 422


def test_waiting_experiments_can_be_cancelled(admin, movement, monkeypatch):
    monkeypatch.setattr(research_service.ResearchRunner, "_next", lambda _: False)
    body = {"name": "x", "dataset_id": movement["id"]}
    experiment = admin("POST", "/experiments", json=body).json()
    path = f"/experiments/{experiment['id']}"
    assert admin("DELETE", path).status_code == 409
    assert admin("POST", f"{path}/cancel").json()["status"] == "cancelled"
    assert admin("POST", f"{path}/cancel").status_code == 409


def test_a_running_experiment_can_be_stopped(admin, client, movement, monkeypatch):
    runner = client.app.state.runtime.research
    original = research_service.subprocess.Popen

    def slow(command, **options):
        return original([command[0], "-c", "import time; time.sleep(60)"], **options)

    monkeypatch.setattr(research_service.subprocess, "Popen", slow)
    body = {"name": "x", "dataset_id": movement["id"]}
    experiment = admin("POST", "/experiments", json=body).json()
    wait_for(lambda: runner.progress_of(uuid.UUID(experiment["id"])) is not None, 10)
    started = time.monotonic()
    admin("POST", f"/experiments/{experiment['id']}/cancel")
    assert finished(admin, experiment["id"])["status"] == "cancelled"
    assert time.monotonic() - started < 10


def test_interrupted_experiments_are_not_left_running(admin, movement):
    with new_session() as db:
        experiment = Experiment(
            name="x",
            kind="movement",
            dataset_id=uuid.UUID(movement["id"]),
            config={},
            status="running",
            author_label="A",
        )
        db.add(experiment)
        db.commit()
        research_service.recover(db)
        db.refresh(experiment)
        assert (experiment.status, experiment.error) == ("failed", "The server stopped.")


def test_model_changes_become_the_deployment_history(admin):
    before = admin("GET", "/research/models").json()
    assert before["deployments"] == []
    assert {m["name"] for m in before["models"] if m["in_use"]} == {"yolo26s", "yolo26s-pose"}
    response = admin("PATCH", "/settings", json={"detection_model": "yolo26n"})
    if response.status_code == 409:
        pytest.skip("yolo26n is not installed")
    (change,) = admin("GET", "/research/models").json()["deployments"]
    assert (change["before"], change["after"]) == ("yolo26s", "yolo26n")


def test_judgements_become_quality_numbers(app, admin, camera):
    add_zone(admin, camera)
    scene = Scene(app, camera)
    for number in range(1, 5):
        scene.enter(number)
        scene.now += 1000
    with new_session() as db:
        events = db.query(DetectionEvent).order_by(DetectionEvent.occurred_at).all()
        for event, sure in zip(events, (0.9, 0.8, 0.4, 0.6), strict=True):
            event.confidence = sure
        ids = [str(e.id) for e in events]
        db.commit()
    for event_id, verdict in zip(ids, ("valid", "valid", "false_positive"), strict=False):
        admin("PUT", f"/events/{event_id}/feedback", json={"verdict": verdict, "note": "=1+1"})
    missed = {
        "camera_id": camera["id"],
        "event_type": "zone_entry",
        "occurred_at": utcnow().isoformat(),
        "note": "Nobody was told",
    }
    assert admin("POST", "/feedback/missed", json=missed).status_code == 201
    result = admin("GET", "/research/feedback").json()
    (entry,) = result["types"]
    assert (entry["reported"], entry["valid"], entry["false_positive"]) == (4, 2, 1)
    assert entry["missed"] == 1 and entry["precision"] == pytest.approx(2 / 3)
    at = {c["confidence"]: (c["valid_kept"], c["false_kept"]) for c in result["calibration"]}
    assert (at[0.4], at[0.5], at[0.85]) == ((2, 1), (2, 0), (1, 0))
    rows = list(csv.DictReader(io.StringIO(admin("GET", "/research/feedback/export").text)))
    assert len(rows) == 4 and rows[-1]["note"] == "'=1+1"  # Not a formula in a spreadsheet.
