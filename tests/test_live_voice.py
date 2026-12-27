import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from chalk import live_voice as voice
from chalk.live_board import Step


def test_bad_path_keeps_valid_ink():
    path = dict(kind="arrow", text="", color="ink", points=[100, 200, 300, 400])
    step = Step.model_validate(
        {
            "heading": "Movement",
            "say": "Watch the water.",
            "draw": [path, {**path, "points": [45, 55, 60]}],
        }
    )
    assert len(step.draw) == 1


def test_failed_tts_keeps_ink_without_resubmission(monkeypatch):
    calls = []

    class Broken:
        def __init__(self, *args):
            pass

        async def __aenter__(self):
            calls.append(1)
            raise voice.SpeechError("closed")

        async def __aexit__(self, *args):
            pass

    monkeypatch.setattr(voice, "Voice", Broken)
    items = [
        {"type": "step", "step": {"say": "First."}},
        {"type": "step", "step": {"say": "Next."}},
        {"type": "done"},
    ]

    async def parts():
        for v in items:
            yield v

    async def gather():
        return [e async for e in voice.speak(parts(), "secret", "en-IN")]

    assert asyncio.run(gather()) == items
    assert calls == [1]


def test_duplex_cancels_other_half():
    done = []

    async def listen():
        try:
            await asyncio.sleep(300)
        finally:
            done.append(True)

    asyncio.run(voice.duplex(listen(), asyncio.sleep(0)))
    assert done == [True]


@pytest.mark.parametrize("origin", ["https://other.invalid", "http://testserver"])
def test_websocket_requires_same_origin_and_owner_session(origin):
    class Accounts:
        cookie = "test"

        def lookup(self, token, kind):
            assert origin == "http://testserver"
            assert kind == "studio" and not token
            return None

    app = FastAPI()
    voice.gateway_listen(
        app, None, dict(CHALK_ENABLE_LIVE="1", CHALK_LIVE_SECRET="t" * 32), Accounts(), None
    )
    url = "/v1/jobs/test/listen?atMs=88&session=b72ad6d9-0497-44a5-91fa-e5c683ec9ca6"
    with (
        TestClient(app) as client,
        pytest.raises(WebSocketDisconnect) as err,
        client.websocket_connect(url, headers={"Origin": origin}),
    ):
        pytest.fail("Should never accept a connection")
    assert err.value.code == 1008
