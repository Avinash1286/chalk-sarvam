"""Check recovery against the exact private bytes sent to the worker."""

import json
from unittest.mock import Mock

import pytest

from chalk.control import sha
from chalk.models import DEFAULT_MODEL
from chalk.options import Generation
from chalk.paid import digest
from chalk.run import RunError, _encode
from scripts import restore
from tests.test_assets import Providers, assets
from tests.test_assets import planned as planned
from tests.test_gateway import ENV
from tests.test_paths import HEADERS, OPTIONS, REQUEST, ROUTE, studio
from tests.test_study_selection import resolve

JOB = "x" * 32


@pytest.fixture
def anyio_backend():
    return "asyncio"


def stage(tmp_path, monkeypatch, raw, **overrides):
    monkeypatch.chdir(tmp_path)
    run = tmp_path / "runs" / f"generated-{JOB}"
    (run / "assets").mkdir(parents=True)
    (run / "plan.json").write_bytes(_encode({"title": "Halves"}))
    (run / "directors.json").write_bytes(b"[]")
    options = Generation.model_validate_json(raw)
    settings = dict(voice=options.voice, quality=options.quality, pace=options.pace)
    if options.language != "en-IN":
        settings["language"] = options.language
    settings.update(plan_sha256=digest(b"[]"), **overrides)
    (run / "assets/manifest.json").write_bytes(_encode({"settings": settings}))
    monkeypatch.setattr(restore, "pack", lambda path: b"zip")
    monkeypatch.setattr(restore, "_load", lambda path: (options.planner_request(), []))


@pytest.mark.anyio
@pytest.mark.parametrize("chapter", [False, True])
@pytest.mark.parametrize("language", ["en-IN", "hi-IN"])
async def test_restore_hashes_the_uploaded_generation(tmp_path, monkeypatch, chapter, language):
    gateway = Mock()
    request = {**OPTIONS, "language": language}
    path = {
        **REQUEST,
        "language": language,
        "status": "ready",
        "title": "Fractions",
        "chapters": [{"title": "Halves", "objective": "Share a pie equally."}],
    }
    if not chapter:
        request.update(topic="What is one half?", model="qwen38-27b")
    gateway.call.side_effect = ([path] if chapter else []) + [{"id": JOB}]
    async with studio({**ENV, "CHALK_ENABLE_PAID": "1"}, gateway) as client:
        route = ROUTE if chapter else "/v1/jobs/generate"
        response = await client.post(route, json=request, headers=HEADERS)
        assert response.status_code == 202
    raw, _ = gateway.upload.call_args.args
    assert gateway.call.call_args.kwargs["details"]["language"] == language
    assert ("language" in json.loads(raw)) == (language != "en-IN")
    assert json.loads(raw)["model"] == (DEFAULT_MODEL if chapter else "qwen38-27b")
    stage(tmp_path, monkeypatch, raw)
    worker = Mock()
    restore.restore(worker, JOB)
    worker.upload.assert_called_once_with(b"zip", "application/zip")
    worker.call.assert_called_once_with(
        "restore",
        id=JOB,
        sourceSha256=sha(raw),
        title="Halves",
        checkpoint=worker.upload.return_value,
    )


def test_untagged_run_preserves_pre_language_source_bytes(planned, monkeypatch):
    assets(planned, Providers())
    (planned / "orbit").rename(planned / f"generated-{JOB}")
    monkeypatch.chdir(planned.parent)
    worker = Mock()
    restore.restore(worker, JOB)
    original = b"""{
  "quality": "high",
  "voice": "aparna_en_edtech",
  "topic": "Why do satellites orbit?",
  "seconds": 60,
  "pace": "normal"
}"""
    assert worker.call.call_args.kwargs["sourceSha256"] == sha(original)


def test_wrong_manifest_language_stops_before_upload(tmp_path, monkeypatch):
    raw = _encode({"topic": "Learning fractions", "language": "hi-IN"})
    stage(tmp_path, monkeypatch, raw, language="en-IN")
    worker = Mock()
    with pytest.raises(RunError, match="do not match"):
        restore.restore(worker, JOB)
    worker.upload.assert_not_called()


def test_study_recovery_binds_original_selection_and_verified_evidence(tmp_path, monkeypatch):
    request = Generation(
        topic="Learning fractions", study={"document": "notes", "mode": "teach", "concepts": []}
    )
    payload = {**request.worker_payload(), "notes": resolve().model_dump()}
    raw = _encode(payload)
    stage(tmp_path, monkeypatch, raw)
    worker = Mock()
    with pytest.raises(RunError, match="--source"):
        restore.restore(worker, JOB)
    source = tmp_path / "source.json"
    source.write_bytes(_encode({**payload, "quality": "medium"}))
    with pytest.raises(RunError, match="does not match"):
        restore.restore(worker, JOB, source=source)
    worker.upload.assert_not_called()
    source.write_bytes(raw)
    restore.restore(worker, JOB, source=source)
    assert worker.call.call_args.kwargs["sourceSha256"] == sha(raw)
