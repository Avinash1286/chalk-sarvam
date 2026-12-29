"""WebSocket contract tests. No network, provider credits, microphone or stored media."""

import asyncio
import base64
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from chalk import live_speech as speech
from chalk.languages import DEFAULT_VOICE, LANGUAGES

KEY = "test-subscription"
BEGIN = {"event": "session.begin", "request_id": "test"}
END = {"event": "session.end", "audio_duration_s": 0.25}
FINAL = {"type": "event", "data": {"event_type": "final"}}


def audio(pcm: bytes) -> dict:
    return {
        "type": "audio",
        "data": {
            "content_type": "audio/pcm",
            "audio": base64.b64encode(pcm).decode(),
        },
    }


class Socket:
    def __init__(self):
        self.sent = []
        self.responses = asyncio.Queue()
        self.connections = 0
        self.closes = 0

    async def connect(self, url, **kwargs):
        self.connections += 1
        self.url = urlsplit(url)
        self.params = dict((k, v[0]) for k, v in parse_qs(self.url.query).items())
        assert self.url.scheme == "wss" and self.url.netloc == "api.sarvam.ai"
        assert kwargs["additional_headers"] == {"api-subscription-key": KEY}
        assert kwargs["logger"].disabled and kwargs["max_queue"] <= 16
        assert KEY not in url
        return self

    def feed(self, *messages):
        for message in messages:
            self.responses.put_nowait(message)

    async def send(self, data):
        self.sent.append(data if isinstance(data, bytes) else json.loads(data))

    async def recv(self):
        message = await self.responses.get()
        if isinstance(message, Exception):
            raise message
        return json.dumps(message)

    async def close(self):
        self.closes += 1


@pytest.fixture
def ws(monkeypatch):
    socket = Socket()
    monkeypatch.setattr(speech, "_DirectConnect", socket.connect)
    return socket


@pytest.mark.parametrize("code", LANGUAGES)
def test_realtime_speech_uses_endpoint_specific_language_tag(ws, code):
    ws.feed(BEGIN, END)

    async def listen():
        async with speech.Ear(KEY, code, []) as ear:
            return [event async for event in ear.events()]

    assert asyncio.run(listen()) == []
    assert ws.params["language_code"] == ("or-IN" if code == "od-IN" else code)


def test_ear_interrupt_partial_and_exactly_one_final_per_utterance(ws):
    ws.feed(
        BEGIN,
        {"event": "vad.speech_start", "utterance_idx": 0},
        {"event": "transcript.partial", "utterance_idx": 0, "text": "यह"},
        {"event": "vad.speech_end", "utterance_idx": 0},
        {"event": "transcript.final", "utterance_idx": 0, "text": "यह क्या है?"},
        {"event": "transcript.final", "utterance_idx": 0, "text": "यह क्या है?"},
        {"event": "transcript.partial", "utterance_idx": 0, "text": "यह"},
        {"event": "vad.speech_start", "utterance_idx": 1},
        {"event": "transcript.final", "utterance_idx": 1, "text": "   "},
        {"event": "transcript.final", "utterance_idx": 2, "text": " क्यों? "},
        END,
    )

    async def listen():
        async with speech.Ear(KEY, "hi-IN", [" प्रकाश ", "प्रकाश", " ", "x" * 65]) as ear:
            await ear.send(bytes(3200))
            return [event async for event in ear.events()]

    assert asyncio.run(listen()) == [
        {"type": "start", "text": "", "id": "0"},
        {"type": "partial", "text": "यह", "id": "0"},
        {"type": "final", "text": "यह क्या है?", "id": "0"},
        {"type": "start", "text": "", "id": "1"},
        {"type": "final", "text": "", "id": "1"},
        {"type": "final", "text": "क्यों?", "id": "2"},
    ]
    assert ws.url.path == "/speech-to-text-realtime/ws"
    assert ws.params["model"] == "saaras:v4" and ws.params["language_code"] == "hi-IN"
    assert json.loads(ws.params["keyterms"]) == ["प्रकाश"]
    assert ws.params["encoding"] == "linear16" and ws.params["sample_rate"] == "16000"
    assert ws.params["stream_type"] == "fast" and ws.params["endpointing"] == "vad"
    assert ws.sent == [bytes(3200)]
    assert ws.connections == ws.closes == 1


def test_ear_checks_packet_size_and_shuts_down_after_reader_cancellation(ws):
    ws.feed(BEGIN)

    async def listen():
        async with speech.Ear(KEY, "en-IN", []) as ear:
            for bad in [b"", b"x", bytes(16002)]:
                with pytest.raises(speech.SpeechError) as error:
                    await ear.send(bad)
                assert error.value.code == "input"
            await ear.send(bytes(16000))
            reader = asyncio.create_task(anext(ear.events()))
            await asyncio.sleep(0)
            reader.cancel()
            with pytest.raises(asyncio.CancelledError):
                await reader
            ws.feed({"event": "transcript.final", "utterance_idx": 0, "text": "late"}, END)

    asyncio.run(listen())
    assert "keyterms" not in ws.params
    assert ws.sent == [bytes(16000), {"event": "end"}]
    assert ws.responses.empty()
    assert ws.closes == 1


def test_ear_rejected_handshake_is_closed_and_sanitized(ws):
    ws.feed({"event": "error", "status_code": 429, "message": KEY})

    async def listen():
        async with speech.Ear(KEY, "en-IN", []):
            pytest.fail("No session began")

    with pytest.raises(speech.SpeechError) as error:
        asyncio.run(listen())
    assert error.value.code == "quota" and KEY not in str(error.value)
    assert ws.connections == ws.closes == 1 and ws.sent == []


@pytest.mark.parametrize("language", LANGUAGES)
def test_one_voice_connection_many_phrases(ws, language):
    speaker = LANGUAGES[language].default_voice
    ws.feed(audio(b"12"), audio(b"34"), FINAL, audio(b"56"), FINAL)

    async def speak():
        async with speech.Voice(KEY, language, speaker) as voice:
            assert [p async for p in voice.say("One.")] == [b"12", b"34"]
            assert [p async for p in voice.say("Two.")] == [b"56"]

    asyncio.run(speak())
    assert ws.url.path == "/text-to-speech/ws"
    assert ws.params == {"model": "bulbul:v4-flash", "send_completion_event": "true"}
    assert ws.sent == [
        {
            "type": "config",
            "data": {
                "language_code": language,
                "speaker": speaker,
                "speech_sample_rate": 24000,
                "output_audio_codec": "linear16",
            },
        },
        {"type": "text", "data": {"text": "One."}},
        {"type": "flush"},
        {"type": "text", "data": {"text": "Two."}},
        {"type": "flush"},
    ]
    assert ws.connections == ws.closes == 1


def test_interrupt_stops_audio_promptly_and_never_reuses_buffered_output(ws):
    ws.feed(audio(b"12"))

    async def interrupt():
        async with speech.Voice(KEY, "en-IN", DEFAULT_VOICE) as voice:
            phrase = voice.say("First.")
            assert await anext(phrase) == b"12"
            with pytest.raises(speech.SpeechError) as error:
                await anext(voice.say("Concurrent."))
            assert error.value.code == "busy"
            reader = asyncio.create_task(anext(phrase))
            await asyncio.sleep(0)
            reader.cancel()
            with pytest.raises(asyncio.CancelledError):
                await reader
            ws.feed(audio(b"34"), FINAL)
            with pytest.raises(speech.SpeechError) as error:
                await anext(voice.say("New turn."))
            assert error.value.code == "closed"

    asyncio.run(interrupt())
    assert [m["type"] for m in ws.sent] == ["config", "text", "flush"]
    assert ws.connections == ws.closes == 1


@pytest.mark.parametrize(
    ("response", "code"),
    [
        ({"type": "error", "data": {"message": KEY, "code": 422}}, "input"),
        ({"type": "audio", "data": {"audio": "?", "content_type": "audio/pcm"}}, "protocol"),
        ({"type": "audio", "data": {"audio": "MTI=", "content_type": "audio/mpeg"}}, "protocol"),
        (audio(b"x"), "protocol"),
        (FINAL, "protocol"),
        (OSError(KEY), "unavailable"),
        (TimeoutError(KEY), "timeout"),
    ],
)
def test_synthesis_failure_never_retries_or_leaks_provider_data(ws, response, code):
    ws.feed(response)

    async def speak():
        async with speech.Voice(KEY, "en-IN", DEFAULT_VOICE) as voice:
            await anext(voice.say("Private text"))

    with pytest.raises(speech.SpeechError) as error:
        asyncio.run(speak())
    assert error.value.code == code and KEY not in str(error.value)
    assert "Private text" not in str(error.value)
    assert [m["type"] for m in ws.sent] == ["config", "text", "flush"]
    assert ws.connections == ws.closes == 1


def test_invalid_profile_and_key_fail_before_connection(ws):
    with pytest.raises(speech.SpeechError):
        speech.Ear(KEY, "unknown", [])
    with pytest.raises(speech.SpeechError):
        speech.Ear("bad\nkey", "en-IN", [])
    with pytest.raises(speech.SpeechError):
        speech.Voice(KEY, "hi-IN", DEFAULT_VOICE)
    assert ws.connections == 0
