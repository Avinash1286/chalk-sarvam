"""Exercise local retention only in per-test private files with a fake control plane."""

import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from chalk import retention
from chalk.assets import _exclusive
from chalk.control import ControlError
from chalk.lesson import LessonRequest
from chalk.models import MODELS
from chalk.paid import digest
from chalk.run import RunError, submit
from tests.plan_stream import plan_response

JOB = "j" * 32
RUN = "generated-" + JOB
NOW = time.time() + 10 * 86400
TICK = int((NOW - 9 * 86400) * 1000)


@pytest.fixture
def lesson(tmp_path, monkeypatch, orbit):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(retention, "time", SimpleNamespace(time=lambda: NOW))
    with httpx.Client(transport=httpx.MockTransport(lambda req: plan_response(orbit))) as client:
        submit(
            LessonRequest(topic="Why do satellites orbit?", seconds=60),
            key="fixture-key",
            root=Path("runs"),
            run_id=RUN,
            client=client,
        )
    run = Path("runs") / RUN
    image = run / "assets/s01/image"
    image.mkdir(parents=True)
    for name in ("request.json", "accepted.json", "board.png"):
        (image / name).write_bytes(b"fixture image")
    fingerprint = digest(b"fixture image")
    (image / "receipt.json").write_text(
        json.dumps(
            dict(
                status="complete",
                prediction_id="saved-id",
                request_sha256=fingerprint,
                response_sha256=fingerprint,
                board_sha256=fingerprint,
            )
        )
    )
    (run / "lesson.mp4").write_bytes(b"fixture movie")
    return run


def confirmed(**changes):
    row = {"id": JOB, "status": "complete", "updatedAt": TICK, **changes}
    return Mock(call=Mock(return_value=row))


@pytest.mark.parametrize("status", ["cancelled", "complete"])
def test_preview_and_expiry_preserve_claims(lesson, status):
    worker = confirmed(status=status)
    before = {p: p.read_bytes() for p in lesson.rglob("*") if p.is_file()}
    receipts = {p: content for p, content in before.items() if p.name == "receipt.json"}
    preview = retention.sweep(worker)
    assert preview == dict(
        preview=True,
        eligible=1,
        bytes=sum(len(v) for p, v in before.items() if p not in receipts),
        retained=0,
        protected=0,
    )
    assert before == {p: p.read_bytes() for p in lesson.rglob("*") if p.is_file()}
    worker.call.assert_called_once_with("retention", id=JOB)
    assert retention.sweep(worker, job=JOB, apply=True) == {**preview, "preview": False}
    assert receipts == {
        p: p.read_bytes() for p in lesson.rglob("*") if p.is_file() and p.suffix != ".lock"
    }
    assert retention.sweep(worker, apply=True)["eligible"] == 0
    with pytest.raises(RunError, match="already exists"):
        submit(
            LessonRequest(topic="Why do satellites orbit?", seconds=60),
            key="test-key",
            root=Path("runs"),
            run_id=RUN,
            client=None,
        )


@pytest.mark.parametrize(
    "change",
    [
        {"status": "queued"},
        {"status": "failed"},
        {"status": "running"},
        {"id": "wrong"},
        {"updatedAt": int(NOW * 1000)},
        {"updatedAt": None},
        {"updatedAt": True},
    ],
)
def test_only_exact_old_terminal_jobs(lesson, change):
    assert retention.sweep(confirmed(**change), apply=True)["eligible"] == 0
    assert (lesson / "lesson.mp4").exists()


@pytest.mark.parametrize(
    "issue",
    ["accepted", "submitted", "unknown", "missing", "corrupt", "changed", "extra", "hardlink"],
)
def test_unsettled_or_foreign_files_protect_entire_run(lesson, issue):
    folder = lesson / "assets/s01/image"
    receipt = folder / "receipt.json"
    if issue == "extra":
        (lesson / "notes.md").write_text("operator copy")
    elif issue == "hardlink":
        Path("foreign").hardlink_to(folder / "board.png")
    elif issue == "changed":
        (folder / "board.png").write_bytes(b"changed")
    elif issue == "missing":
        receipt.unlink()
    elif issue == "corrupt":
        receipt.write_text("{")
    else:
        receipt.write_text(json.dumps({**json.loads(receipt.read_bytes()), "status": issue}))
    result = retention.sweep(confirmed(), apply=True)
    assert result["eligible"] == 0 and result["protected"] == 1
    assert (lesson / "brief.json").exists()


def test_linked_tree_is_not_traversed(lesson):
    foreign = Path("foreign")
    foreign.mkdir()
    (foreign / "lesson.wav").write_bytes(b"keep")
    linked = lesson / "assets/s02"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(foreign.resolve()), str(linked.resolve()))
    else:
        linked.symlink_to(foreign.resolve(), target_is_directory=True)
    assert retention.sweep(confirmed(), apply=True)["protected"] == 1
    assert (foreign / "lesson.wav").read_bytes() == b"keep"


@pytest.mark.parametrize("lock", [".assets.lock", ".video.lock"])
def test_active_lock_prevents_expiry(lesson, lock):
    with _exclusive(lesson, lock):
        assert retention.sweep(confirmed(), apply=True)["protected"] == 1
    assert (lesson / "lesson.mp4").exists()


def test_control_unavailable_or_scope_mismatch(lesson):
    worker = Mock(call=Mock(side_effect=ControlError()))
    assert retention.sweep(worker, job="b" * 32, apply=True)["eligible"] == 0
    with pytest.raises(ValueError):
        retention.sweep(worker, days=0, apply=True)
    with pytest.raises(ValueError):
        retention.sweep(worker, job="../outside", apply=True)
    with pytest.raises(ControlError):
        retention.sweep(worker, apply=True)
    assert (lesson / "lesson.mp4").exists()


def test_interrupted_expiry_keeps_receipts_and_can_resume(lesson, monkeypatch):
    original = Path.unlink
    removed = []

    def stop_after_first(path):
        if removed:
            raise OSError("simulated interruption")
        removed.append(path)
        original(path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", stop_after_first)
        assert retention.sweep(confirmed(), apply=True)["protected"] == 1
    assert removed == [lesson / "brief.json"]
    assert (lesson / "receipt.json").exists()
    assert retention.sweep(confirmed(), apply=True)["eligible"] == 1
    assert (lesson / "assets/s01/image/receipt.json").exists()


def test_recent_private_files_are_held(lesson, monkeypatch):
    monkeypatch.setattr(retention, "time", SimpleNamespace(time=lambda: NOW - 6 * 86400))
    worker = confirmed()
    assert retention.sweep(worker, apply=True)["retained"] == 1
    worker.call.assert_not_called()
    assert (lesson / "brief.json").exists()


def test_model_bound_plan_correction_receipts_survive_expiry(lesson):
    model = next(m for m in MODELS if m != "sarvam-105b")
    correction = lesson / "plan-correction"
    correction.mkdir()
    receipt = json.loads((lesson / "receipt.json").read_bytes())
    payload = json.loads((lesson / "request.json").read_bytes())
    for folder in (lesson, correction):
        req = json.dumps({**payload, "model": model}).encode()
        (folder / "request.json").write_bytes(req)
        (folder / "response.bin").write_bytes((lesson / "response.bin").read_bytes())
        saved = {**receipt, "model": model, "request_sha256": digest(req)}
        if folder == lesson:
            saved["accepted_operation"] = "plan-correction"
        (folder / "receipt.json").write_text(json.dumps(saved))
    marker = correction / "receipt.json"
    marker.write_text(json.dumps({**saved, "model": "unknown"}))
    assert retention.sweep(confirmed(), apply=True)["protected"] == 1
    marker.write_text(json.dumps(saved))
    assert retention.sweep(confirmed(), apply=True)["eligible"] == 1
    assert json.loads(marker.read_bytes()) == saved
    assert not (correction / "request.json").exists()
