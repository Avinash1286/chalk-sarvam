"""Voice questions use a one-shot worker claim, never the movie input store."""

import base64
import io
import json
import wave
from threading import Event

import httpx
import pytest

from chalk.control import Control
from chalk.dictation import _process_one, start_dictation
from chalk.gateway import create_app
from chalk.paid import STT, digest

ENV = {
    "CHALK_API_TOKEN": "a" * 40,
    "CHALK_GATEWAY_SECRET": "g" * 40,
    "CHALK_CONVEX_SITE": "https://control.invalid",
    "CHALK_CONVEX_URL": "https://files.invalid",
    "CHALK_ENABLE_PAID": "1",
}
HEADERS = {
    "Authorization": "Bearer " + ENV["CHALK_API_TOKEN"],
    "Content-Type": "audio/wav",
    "Idempotency-Key": "first",
    "X-Chalk-Language": "hi-IN",
    "X-Chalk-Request": "studio-v1",
}
TOPIC = "आकाश नीला क्यों दिखता है?"
PATH = "/v1/dictation"


def recording(frames=4000, rate=16000):
    data = io.BytesIO()
    with wave.open(data, "wb") as output:
        output.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        output.writeframes(b"\x01\x00" * frames)
    return data.getvalue()


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def studio(anyio_backend):
    calls = []
    env = ENV.copy()
    result = {"status": "complete", "transcript": TOPIC}

    def handle(request):
        assert request.headers["authorization"] == "Bearer " + env["CHALK_GATEWAY_SECRET"]
        body = json.loads(request.content)
        calls.append((request.url.path, body))
        if request.url.path == "/internal/dictate":
            return httpx.Response(200, json={"id": "clip"})
        assert request.url.path == "/internal/dictationStatus"
        return httpx.Response(200, json={**result, "internal": "private"})

    service = Control(env, "gateway", transport=httpx.MockTransport(handle))
    app = create_app(env, control=service)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            base_url="https://studio.test", transport=httpx.ASGITransport(app=app)
        ) as client,
    ):
        yield client, calls, env, result


@pytest.mark.anyio
async def test_voice_is_private_and_never_submits_a_generation(studio):
    client, calls, _, _ = studio
    clip = recording(26 * 16000)
    response = await client.post(PATH, content=clip, headers=HEADERS)
    assert response.status_code == 200 and response.json() == {"transcript": TOPIC}
    assert "no-store" in response.headers["cache-control"]
    owner = digest(ENV["CHALK_API_TOKEN"].encode())
    assert calls == [
        (
            "/internal/dictate",
            dict(
                key=digest(b"first"),
                language="hi-IN",
                owner=owner,
                audio=base64.b64encode(clip).decode(),
                sha256=digest(clip),
            ),
        ),
        ("/internal/dictationStatus", {"owner": owner, "id": "clip"}),
    ]


@pytest.mark.anyio
async def test_voice_refuses_bad_requests_before_the_queue(studio):
    client, calls, env, _ = studio
    valid = recording()
    for extra, audio, status in [
        ({"Authorization": ""}, valid, 401),
        ({"X-Chalk-Request": ""}, valid, 403),
        ({"Origin": "https://other.invalid"}, valid, 403),
        ({"Content-Type": "audio/webm"}, valid, 415),
        ({"X-Chalk-Language": "fr-FR"}, valid, 422),
        ({"Idempotency-Key": ""}, valid, 422),
        ({}, recording(3999), 422),
        ({}, recording(26 * 16000 + 1), 413),
        ({}, recording(rate=24000), 422),
        ({}, valid[:-1], 422),
        ({}, b"not a wave file", 422),
    ]:
        response = await client.post(PATH, headers={**HEADERS, **extra}, content=audio)
        assert response.status_code == status
    env["CHALK_ENABLE_PAID"] = "0"
    assert (await client.post(PATH, headers=HEADERS, content=valid)).status_code == 403
    assert not calls


@pytest.mark.anyio
@pytest.mark.parametrize(("state", "status"), [("silent", 422), ("failed", 503), ("expired", 504)])
async def test_voice_errors_do_not_leak_or_resubmit(studio, state, status):
    client, calls, _, result = studio
    result["status"] = state
    response = await client.post(PATH, content=recording(), headers=HEADERS)
    assert response.status_code == status and TOPIC not in response.text
    assert len(calls) == 2


class Claims:
    def __init__(self):
        clip = recording()
        self.item = {
            "id": "clip",
            "lease": "lease",
            "language": "hi-IN",
            "audio": base64.b64encode(clip).decode(),
            "sha256": digest(clip),
        }
        self.receipts = []
        self.done = Event()

    def call(self, op, **body):
        if op == "claimDictation":
            result, self.item = self.item, None
            return result
        assert op == "finishDictation"
        self.receipts.append(body)
        self.done.set()


@pytest.mark.parametrize("language", ["hi-IN", "gu-IN", "kn-IN", "ml-IN", "pa-IN", "od-IN"])
def test_background_worker_uses_the_selected_language(language):
    service = Claims()
    service.item["language"] = language

    def send(request):
        assert str(request.url) == STT
        assert request.headers["api-subscription-key"] == "test-only"
        for value in [language.encode(), b"transcribe", b"saaras:v4", recording()]:
            assert value in request.content
        return httpx.Response(200, json={"transcript": " " + TOPIC})

    stop = start_dictation(
        service,
        {**ENV, "SARVAM_API_KEY": "test-only"},
        transport=httpx.MockTransport(send),
    )
    try:
        assert service.done.wait(3)
    finally:
        stop()
    assert service.receipts == [
        {"id": "clip", "lease": "lease", "status": "complete", "transcript": TOPIC}
    ]


@pytest.mark.parametrize("failure", ["digest", "timeout", "rate_limit", "empty", "malformed"])
def test_failed_or_uncertain_transcription_does_not_retry(failure):
    service = Claims()
    calls = []
    if failure == "digest":
        service.item["sha256"] = "0" * 64

    def send(request):
        calls.append(request.url)
        if failure == "timeout":
            raise httpx.ReadTimeout("private transport error")
        if failure == "rate_limit":
            return httpx.Response(429)
        if failure == "empty":
            return httpx.Response(200, json={"transcript": " \n "})
        return httpx.Response(200, json={"unexpected": []})

    with httpx.Client(transport=httpx.MockTransport(send)) as client:
        assert _process_one(service, client, "test-only")
        assert not _process_one(service, client, "test-only")
    assert len(calls) == (0 if failure == "digest" else 1)
    status = "silent" if failure == "empty" else "failed"
    assert service.receipts == [{"id": "clip", "lease": "lease", "status": status}]
