"""Offline delayed responses, complete provider-boundary answers and cancellation."""

import json
import socket
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from chalk import run, worker
from chalk.control import ControlError
from chalk.models import CEREBRAS_ENDPOINT, SARVAM_ENDPOINT
from chalk.paid import TTS, exchange
from chalk.sarvam import ReplyError, read_completion
from tests.plan_stream import plan_response

ENV = {
    "CHALK_ENABLE_PAID": "1",
    "SARVAM_API_KEY": "sarvam-dummy",
    "CEREBRAS_API_KEY": "cerebras-dummy",
    "PRUNA_API_KEY": "pruna-dummy",
}


def _source(model):
    return json.dumps({"topic": "Why do satellites orbit?", "seconds": 60, "model": model}).encode()


@pytest.mark.parametrize(
    ("model", "endpoint"),
    [("qwen38-27b", SARVAM_ENDPOINT), ("inkling-2-small", CEREBRAS_ENDPOINT)],
)
def test_leased_video_waits_for_delayed_plan_and_nonstream_direction(
    tmp_path, monkeypatch, orbit, model, endpoint
):
    monkeypatch.chdir(tmp_path)
    clock = SimpleNamespace(now=0)
    monkeypatch.setattr(run, "time", SimpleNamespace(perf_counter=lambda: clock.now))
    seen = []
    orbit["lesson_arc"]["running_example"] = ("The satellite falls as Earth curves. " * 300).strip()

    class Stream(httpx.SyncByteStream):
        def __iter__(self):
            clock.now = 240
            yield b": still working\n\n"
            clock.now = 540
            yield plan_response(orbit, "length").content

    def provider(request):
        seen.append(str(request.url))
        timeout = request.extensions["timeout"]
        assert timeout["connect"] and timeout["write"] and timeout["pool"]
        if request.url == TTS:
            assert timeout["read"] == 180
            return httpx.Response(200, content=b"speech")
        assert str(request.url) == endpoint and timeout["read"] is None
        if len(seen) == 1:
            return httpx.Response(200, stream=Stream())
        assert not json.loads(request.content)["stream"]
        return httpx.Response(
            200,
            json={"choices": [{"finish_reason": "length", "message": {"content": '{"ok":1}'}}]},
        )

    def build(*, client, **kw):
        raw = exchange(
            tmp_path / "direction",
            client=client,
            key="dummy-key",
            url=endpoint,
            body={"model": model, "stream": False},
        )
        answer, _ = read_completion(raw, streaming=False, allow_complete_length=True)
        assert answer == {"ok": 1}
        client.post(TTS)

    monkeypatch.setattr(
        httpx, "Client", partial(httpx.Client, transport=httpx.MockTransport(provider))
    )
    monkeypatch.setattr(worker, "build", build)
    with worker.renewing(Mock(), {"id": "task", "lease": "test"}) as check:
        assert worker.generate(ENV, _source(model), tmp_path, "one", check, None) == orbit["title"]
    assert seen == [endpoint, endpoint, TTS]
    folder = tmp_path / "one"
    receipt = json.loads((folder / "receipt.json").read_bytes())
    assert receipt["status"] == "complete" and receipt["elapsed_ms"] == 540_000
    assert not (folder / "plan-correction").exists()
    replay = json.loads((folder / "plan.json").read_bytes())
    assert replay["lesson_arc"]["running_example"] == orbit["lesson_arc"]["running_example"]


@pytest.mark.parametrize("content", ['{"ok":', '{"a":1,"a":2}', '{"a":1} junk', ""])
def test_never_accept_an_incomplete_or_ambiguous_length_response(content):
    raw = {"choices": [{"message": {"content": content}, "finish_reason": "length"}]}
    with pytest.raises(ReplyError, match="truncated"):
        read_completion(json.dumps(raw).encode(), streaming=False, allow_complete_length=True)


def test_reject_refusal_even_with_valid_json_at_length():
    message = {"content": '{"ok":1}', "refusal": "declined"}
    raw = {"choices": [{"message": message, "finish_reason": "length"}]}
    with pytest.raises(ReplyError, match="generation_stopped"):
        read_completion(json.dumps(raw).encode(), streaming=False, allow_complete_length=True)


def test_lease_loss_releases_a_silent_model_before_response_headers(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    service = Mock()
    waiting = Event()
    local, peer = socket.socketpair()

    def provider(request):
        stream = SimpleNamespace(get_extra_info=lambda name: local if name == "socket" else None)
        request.extensions["trace"]("connection.start_tls.complete", {"return_value": stream})
        waiting.set()
        try:
            assert local.recv(1) == b""
        except OSError as exc:
            assert not isinstance(exc, TimeoutError)
        raise httpx.ReadError("cancelled")

    monkeypatch.setattr(
        httpx, "Client", partial(httpx.Client, transport=httpx.MockTransport(provider))
    )
    with local, peer, worker.renewing(service, {"id": "task", "lease": "test"}) as check:
        local.settimeout(4)
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(
                worker.generate, ENV, _source("qwen38-27b"), tmp_path, "one", check, None
            )
            assert waiting.wait(3)
            service.call.side_effect = ControlError(409)
            with pytest.raises(ControlError):
                check(max_age=0)
            with pytest.raises(run.RunError):
                future.result(timeout=3)
    receipt = json.loads((tmp_path / "one/receipt.json").read_bytes())
    assert receipt["status"] == "unknown"
    assert not (tmp_path / "one/plan-correction").exists()
