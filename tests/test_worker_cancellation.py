"""Exercise deletion and replacement against a fake clock and offline provider streams."""

import json
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from chalk import pruna, run, worker
from chalk.control import ControlError
from chalk.paid import TTS
from chalk.sarvam import ENDPOINT
from tests.plan_stream import plan_response

ENV = {"CHALK_ENABLE_PAID": "1", "SARVAM_API_KEY": "fake-sarvam", "PRUNA_API_KEY": "fake-pruna"}
RAW = b'{"topic":"Why do satellites orbit?","seconds":60}'
LEASE = {"id": "first", "lease": "original"}
JOB = {**LEASE, "kind": "generate", "source": {}}


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    control = SimpleNamespace(now=0, expired=None, calls=[], chunks=lambda source: [RAW])
    clock = SimpleNamespace(perf_counter=lambda: control.now, monotonic=lambda: control.now)
    monkeypatch.setattr(worker, "time", clock)
    monkeypatch.setattr(run, "time", clock)

    def call(op, **body):
        control.calls.append((op, body["id"], control.now))
        if control.expired and body["id"] == LEASE["id"]:
            raise ControlError(control.expired)

    control.call = call
    return control


def offline(monkeypatch, provider):
    client = partial(httpx.Client, transport=httpx.MockTransport(provider))
    monkeypatch.setattr(httpx, "Client", client)


@pytest.mark.parametrize("status", [409, 503])
def test_lease_lost_before_planning_does_not_reserve_a_paid_request(store, tmp_path, status):
    store.expired = status
    assert not worker.process(store, JOB, ENV)
    assert store.calls == [("heartbeat", "first", 0)]
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize("status", [409, 503])
def test_offline_replay_reports_conflicts_but_leaves_outages_to_watchdog(
    store, monkeypatch, status
):
    def unpack(raw, run):
        assets = run / "assets"
        assets.mkdir(parents=True)
        manifest = {"duration_samples": 24000, "sample_rate": 24000, "scenes": []}
        (assets / "manifest.json").write_text(json.dumps(manifest))

    def publish(op, **data):
        if op == "segment":
            raise ControlError(status)
        if op == "fail":
            store.calls.append(data)

    store.call = publish
    store.upload = lambda *_: {}
    paid = Mock(side_effect=AssertionError("unexpected provider request"))
    monkeypatch.setattr(worker, "generate", paid)
    monkeypatch.setattr(worker, "unpack", unpack)
    monkeypatch.setattr(worker, "render", lambda **kw: kw["on_segment"](0, b"segment", 1))
    replay = {**JOB, "checkpoint": True, "attempt": 4, "title": "Orbit"}
    assert not worker.process(store, replay, ENV)
    paid.assert_not_called()
    expected = [{**LEASE, "error": "render_failed"}] if status == 409 else []
    assert store.calls == expected


def test_delete_during_stream_releases_worker_for_new_plan(store, tmp_path, monkeypatch, orbit):
    sent = []

    class Body(httpx.SyncByteStream):
        def __iter__(self):
            store.expired = 409
            for store.now in (0.25, 0.5, 0.75, 1.0):
                yield b": keepalive\n\n"
            pytest.fail("The deleted lesson kept the worker busy.")

    def provider(request):
        assert str(request.url) == ENDPOINT
        sent.append(store.now)
        if len(sent) == 1:
            return httpx.Response(200, stream=Body())
        return plan_response(orbit)

    offline(monkeypatch, provider)
    build = Mock()
    monkeypatch.setattr(worker, "build", build)
    assert not worker.process(store, JOB, ENV)
    assert store.calls == [("heartbeat", "first", 0), ("heartbeat", "first", 1)]
    old = tmp_path / "runs/generated-first"
    receipt = json.loads((old / "receipt.json").read_bytes())
    assert receipt["status"] == "unknown" and receipt["failure"] == "lease_lost"
    assert not (old / "plan.json").exists()
    with worker.renewing(store, {"id": "second", "lease": "new"}) as check:
        title = worker.generate(ENV, RAW, tmp_path, "second", check, None)
    assert title == orbit["title"]
    assert sent == [0, 1]
    assert build.call_count == 1 and build.call_args.kwargs["run_id"] == "second"


def test_delete_at_end_of_short_plan_skips_media(store, tmp_path, monkeypatch, orbit):
    def provider(request):
        store.expired = 409
        return plan_response(orbit)

    offline(monkeypatch, provider)
    build = Mock()
    monkeypatch.setattr(worker, "build", build)
    assert not worker.process(store, JOB, ENV)
    build.assert_not_called()
    plan = tmp_path / "runs/generated-first/receipt.json"
    assert json.loads(plan.read_bytes())["status"] == "complete"


def test_concurrent_scene_posts_share_a_check_and_stop_on_loss(store, tmp_path, monkeypatch, orbit):
    sent = []

    def provider(request):
        if str(request.url) == ENDPOINT:
            return plan_response(orbit)
        assert str(request.url) == TTS
        sent.append(store.now)
        return httpx.Response(200)

    def build(*, client, **kwargs):
        ready = Barrier(6, timeout=5)

        def post():
            ready.wait()
            client.post(TTS)

        with ThreadPoolExecutor(6) as pool:
            store.now = 0.3
            batch = [pool.submit(post) for _ in range(6)]
            for future in batch:
                future.result()
            store.now = 0.6
            store.expired = 409
            batch = [pool.submit(post) for _ in range(6)]
            for future in batch:
                with pytest.raises(ControlError):
                    future.result()
        store.expired = None
        client.post(TTS)  # A failed lease stays fenced, even if the service recovers.

    offline(monkeypatch, provider)
    monkeypatch.setattr(worker, "build", build)
    with worker.renewing(store, LEASE) as check, pytest.raises(ControlError):
        worker.generate(ENV, RAW, tmp_path, "first", check, None)
    assert sent == [0.3] * 6
    assert [at for _, _, at in store.calls if at] == [0.3, 0.6]


def test_deletion_preserves_an_accepted_prediction(store, tmp_path, monkeypatch, orbit):
    board = tmp_path / "board"
    acceptance = b'{"id":"already-submitted"}'

    def provider(request):
        if str(request.url) == ENDPOINT:
            return plan_response(orbit)
        assert request.method == "POST" and str(request.url) == pruna.ENDPOINT
        store.now = 1.5
        store.expired = 409
        return httpx.Response(201, content=acceptance)

    def build(*, client, pruna_key, **kwargs):
        pruna.generate(
            client=client,
            key=pruna_key,
            prompt='{"heading":"Orbit"}',
            quality="high",
            directory=board,
        )

    offline(monkeypatch, provider)
    monkeypatch.setattr(worker, "build", build)
    with worker.renewing(store, LEASE) as check, pytest.raises(ControlError):
        worker.generate(ENV, RAW, tmp_path, "first", check, None)
    receipt = json.loads((board / "receipt.json").read_bytes())
    assert receipt["status"] == "accepted" and receipt["prediction_id"] == "already-submitted"
    assert (board / "accepted.json").read_bytes() == acceptance
