import os
from unittest.mock import Mock

import httpx
import pytest

from chalk.gateway import create_app
from chalk.wake import IdlePoll, notify_workers
from tests.test_dictation import HEADERS, recording
from tests.test_gateway import AUTH, ENV


def test_absent_or_unwritable_marker_keeps_original_polling(tmp_path):
    for env in ({}, {"CHALK_WAKE_FILE": str(tmp_path / "missing" / "wake")}):
        notify_workers(env)
        stop = Mock()
        IdlePoll(env, 0.6, stop).wait()
        stop.wait.assert_called_once_with(0.6)


@pytest.mark.parametrize("max_idle", [8, 30])
def test_bounded_fallback_and_broadcast_to_independent_listeners(tmp_path, max_idle):
    marker = tmp_path / "wake"
    env = {"CHALK_WAKE_FILE": str(marker)}
    notify_workers(env)
    os.utime(marker, (1, 1))
    stop = Mock()
    stop.wait.return_value = False
    listeners = [IdlePoll(env, 1, stop, max_idle=max_idle) for _ in range(2)]
    for idle in listeners:
        for _ in range(10):
            idle.wait()
        stop.reset_mock()
        idle.wait()
        assert stop.wait.call_count == max_idle * 10

    def during_wait(delay):
        assert delay == 0.1
        notify_workers(env)
        return False

    stop.reset_mock()
    stop.wait.side_effect = during_wait
    for idle in listeners:
        idle.wait()
    stop.wait.assert_called_once_with(0.1)
    assert marker.read_bytes() == b""


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_wake_only_after_enqueue_and_before_waiting_for_speech(tmp_path):
    marker = tmp_path / "wake"
    env = dict(ENV, CHALK_WAKE_FILE=str(marker), CHALK_ENABLE_PAID="1")

    def respond(op, **kwargs):
        if op == "dictationStatus":
            assert marker.exists()
            return {"status": "complete", "transcript": "ok"}
        assert op in {"resume", "dictate"} and not marker.exists()
        return {"id": "123"}

    control = Mock()
    control.call.side_effect = respond
    app = create_app(env, control=control)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            base_url="http://local", transport=httpx.ASGITransport(app=app)
        ) as client,
    ):
        marker.unlink()
        url = "/v1/jobs/123/resume"
        denied = await client.post(url, headers={"Idempotency-Key": "key"})
        assert denied.status_code == 401 and not marker.exists()
        queued = await client.post(url, headers={**AUTH, "Idempotency-Key": "key"})
        assert queued.status_code == 202 and marker.exists()
        marker.unlink()
        speech = await client.post("/v1/dictation", headers=HEADERS, content=recording())
        assert speech.json() == {"transcript": "ok"}
