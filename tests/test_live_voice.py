import asyncio
import json
from contextlib import aclosing

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from chalk import live_voice as voice
from chalk import live_worker
from chalk.live_board import Step
from chalk.live_gateway import TurnResponse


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

    assert asyncio.run(gather()) == [
        {**items[0], "audioPending": True},
        {"type": "audio"},
        *items[1:],
    ]
    assert calls == [1]


class FakeVoice:
    def __init__(self, *args):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def say(self, text):
        yield b"ab"
        yield b"cd"


def part(say):
    return {"type": "step", "step": {"say": say}}


def test_symbols_stay_on_screen_while_bulbul_gets_spoken_words(monkeypatch):
    original = "It reaches −5°C. The area is 19.63 cm²."
    spoken = []

    class Voice(FakeVoice):
        async def say(self, text):
            spoken.append(text)
            yield b"ab"

    async def steps():
        yield part(original)

    async def run():
        return [e async for e in voice.speak(steps(), "key", "en-IN")]

    monkeypatch.setattr(voice, "Voice", Voice)
    assert asyncio.run(run())[0] == {**part(original), "audioPending": True}
    assert spoken == ["It reaches minus 5°C. The area is 19.63 square centimeters."]


def test_ink_precedes_handshake_and_generation_overlaps_speech(monkeypatch):
    connecting = asyncio.Event()
    open_socket = asyncio.Event()
    speaking = asyncio.Event()
    second_ready = asyncio.Event()
    calls = []

    class Voice(FakeVoice):
        async def __aenter__(self):
            connecting.set()
            await open_socket.wait()
            return self

        async def say(self, text):
            calls.append(text)
            speaking.set()
            await second_ready.wait()
            yield b"abcd"

    async def steps():
        await connecting.wait()
        yield part("one")
        await speaking.wait()
        yield part("two")
        second_ready.set()
        yield {"type": "done"}

    async def run():
        async with asyncio.timeout(3):
            stream = voice.speak(steps(), "key", "en-IN")
            assert await anext(stream) == {**part("one"), "audioPending": True}
            assert not calls
            open_socket.set()
            assert [v async for v in stream] == [
                {"type": "audio", "pcm": "YWJjZA=="},
                {**part("two"), "audioPending": True},
                {"type": "audio", "pcm": "YWJjZA=="},
                {"type": "done"},
            ]
            assert calls == ["one", "two"]

    monkeypatch.setattr(voice, "Voice", Voice)
    asyncio.run(run())


def test_broken_phrase_discards_partial_pcm_and_does_not_retry(monkeypatch):
    calls = []

    class Broken(FakeVoice):
        async def say(self, text):
            calls.append(text)
            yield b"ab"
            raise voice.SpeechError("closed")

    async def steps():
        yield part("one")
        yield part("two")
        yield {"type": "done"}

    async def run():
        return [v async for v in voice.speak(steps(), "key", "en-IN")]

    monkeypatch.setattr(voice, "Voice", Broken)
    assert asyncio.run(run()) == [
        {**part("one"), "audioPending": True},
        {"type": "audio"},
        part("two"),
        {"type": "done"},
    ]
    assert calls == ["one"]


def test_stream_error_cancels_voice_setup_and_propagates(monkeypatch):
    connecting = asyncio.Event()
    stopped = asyncio.Event()

    class Opening(FakeVoice):
        async def __aenter__(self):
            connecting.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

    async def rejected():
        await connecting.wait()
        raise ValueError("incomplete")
        yield

    async def run():
        async with asyncio.timeout(3):
            with pytest.raises(ValueError, match="incomplete"):
                await anext(voice.speak(rejected(), "key", "en-IN"))
            assert stopped.is_set()

    monkeypatch.setattr(voice, "Voice", Opening)
    asyncio.run(run())


def test_disconnect_with_full_queue_closes_both_sources(monkeypatch):
    full = asyncio.Event()
    speech = asyncio.Event()
    closed = []

    class Blocked(FakeVoice):
        async def say(self, text):
            speech.set()
            await asyncio.Event().wait()
            yield b"ab"

        async def __aexit__(self, *args):
            closed.append("voice")

    async def steps():
        try:
            yield part("one")
            await speech.wait()
            yield part("two")
            yield part("three")
            full.set()
            yield part("four")
            pytest.fail("reader should be blocked by backpressure")
        finally:
            closed.append("reader")

    async def run():
        async with asyncio.timeout(3):
            stream = voice.speak(steps(), "key", "en-IN")
            assert (await anext(stream))["audioPending"]
            audio = asyncio.create_task(anext(stream))
            await full.wait()
            audio.cancel()
            with pytest.raises(asyncio.CancelledError):
                await audio
            assert sorted(closed) == ["reader", "voice"]

    monkeypatch.setattr(voice, "Voice", Blocked)
    asyncio.run(run())


@pytest.mark.parametrize("spoken", [True, False])
def test_worker_reports_per_turn_timings(monkeypatch, spoken):
    async def answer(*args):
        yield part("one")
        yield {"type": "done", "usage": {}}

    monkeypatch.setattr(voice, "Voice", FakeVoice)
    monkeypatch.setattr(live_worker, "answer", answer)
    secret = "t" * 32
    app = live_worker.worker(
        secret,
        "key",
        cerebras_key="private-ink",
        transport=httpx.MockTransport(lambda r: pytest.fail("network")),
    )
    with TestClient(app) as client:
        response = client.post(
            "/turn",
            headers={"Authorization": "Bearer " + secret},
            json={
                "cue": {"language": "en-IN"},
                "request": {"question": "Why?", "atMs": 0, "spoken": spoken},
            },
        )
        assert response.status_code == 200
        rows = list(map(json.loads, response.text.splitlines()))
        assert rows[-1]["type"] == "done"
        timing = rows[-1]["timings"]
        assert timing["firstStepMs"] >= 0
        if spoken:
            assert timing["firstAudioMs"] >= timing["firstStepMs"]
            assert rows[:-1] == [
                {**part("one"), "audioPending": True},
                {"type": "audio", "pcm": "YWJjZA=="},
            ]
        else:
            assert "firstAudioMs" not in timing
            assert rows[:-1] == [part("one")]


@pytest.mark.parametrize("during_send", [True, False])
def test_asgi_disconnect_allows_async_cleanup(monkeypatch, during_send):
    disconnect = asyncio.Event()
    closed = []

    class Delayed(FakeVoice):
        async def __aexit__(self, *args):
            await asyncio.sleep(0)
            closed.append("socket")

        async def say(self, text):
            disconnect.set()
            await asyncio.Event().wait()
            yield b"ab"

    async def steps():
        try:
            yield part("one")
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            closed.append("reader")

    async def events():
        async with aclosing(voice.speak(steps(), "key", "en-IN")) as stream:
            async for event in stream:
                yield json.dumps(event)

    async def send(msg):
        if during_send and msg["type"] == "http.response.body":
            disconnect.set()
            await asyncio.Event().wait()

    async def receive():
        await disconnect.wait()
        return {"type": "http.disconnect"}

    async def run():
        async with asyncio.timeout(3):
            await TurnResponse(events())(
                {"type": "http", "asgi": {"spec_version": "2.3"}}, receive, send
            )
            assert sorted(closed) == ["reader", "socket"]

    monkeypatch.setattr(voice, "Voice", Delayed)
    asyncio.run(run())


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
