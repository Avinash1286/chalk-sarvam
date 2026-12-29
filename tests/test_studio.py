"""Exercise private Studio with real FastAPI cookies and an isolated control transport."""

import json

import httpx
import pytest

from chalk.accounts import COOKIE, provision
from chalk.control import Control
from chalk.gateway import create_app
from chalk.languages import LANGUAGES
from chalk.models import DEFAULT_MODEL, MODELS
from chalk.options import Generation

WRITE = {"Origin": "https://studio.test", "X-Chalk-Request": "studio-v1"}
CREDENTIALS = {"username": "Student", "password": "temporary local test passphrase"}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def studio(tmp_path, anyio_backend, session_store):
    env = {
        "CHALK_ACCOUNTS": str(tmp_path),
        "CHALK_API_TOKEN": "a" * 40,
        "CHALK_GATEWAY_SECRET": "g" * 40,
        "CHALK_CONVEX_SITE": "https://control.invalid",
        "CHALK_CONVEX_URL": "https://files.invalid",
        "CHALK_ENABLE_PAID": "1",
    }
    provision(tmp_path, **CREDENTIALS)
    provision(tmp_path, "Other", CREDENTIALS["password"])
    calls = []
    settings = {}

    def send(request):
        body = json.loads(request.content)
        op = request.url.path.split("/")[-1]
        calls.append((op, body))
        match op:
            case "issueSession" | "session" | "consumeSession" | "revokeSessions":
                return session_store(op, body)
            case "preferences":
                return httpx.Response(200, content=json.dumps(settings.get(body["owner"])))
            case "savePreferences":
                prefs = {k: v for k, v in body.items() if k != "owner"}
                prefs["revision"] += 1
                settings[body["owner"]] = prefs
                return httpx.Response(200, json=prefs)
            case "library":
                return httpx.Response(200, json={"items": [], "cursor": None})
            case "upload":
                return httpx.Response(200, json={"url": "https://files.invalid/payload"})
            case "payload":
                return httpx.Response(200, json={"storageId": "private"})
            case "create" | "resume":
                return httpx.Response(200, json={"id": "new", "status": "queued"})
            case _:
                return httpx.Response(404)

    service = Control(env, "gateway", transport=httpx.MockTransport(send))
    app = create_app(env, control=service)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=WRITE["Origin"]
        ) as client,
    ):
        yield client, calls


@pytest.mark.anyio
async def test_login_scope_and_revocation(studio):
    client, calls = studio
    assert (await client.get("/v1/auth/config")).json() == {"mode": "local"}
    assert (await client.get("/v1/auth/start")).status_code == 404
    for path in ("session", "jobs", "settings", "jobs/test/lesson.mp4"):
        assert (await client.get("/v1/" + path)).status_code == 401
    for headers in ({}, {**WRITE, "Origin": "https://external.invalid"}):
        assert (
            await client.post("/v1/session", json=CREDENTIALS, headers=headers)
        ).status_code == 403
    assert (
        await client.post("/v1/session", json={**CREDENTIALS, "password": "wrong"}, headers=WRITE)
    ).status_code == 401
    login = await client.post("/v1/session", json=CREDENTIALS, headers=WRITE)
    assert login.status_code == 204
    for value in ("httponly", "samesite=strict", "secure"):
        assert value in login.headers["set-cookie"].lower()
    token = client.cookies[COOKIE]
    session = await client.get("/v1/session")
    assert session.json()["user"]["display_name"] == "Student"
    assert session.json()["config"]["generation_enabled"]
    assert session.json()["config"]["tutor_enabled"] is False
    assert token not in session.text
    assert CREDENTIALS["password"] not in session.text
    assert (await client.get("/v1/jobs")).status_code == 200
    assert calls[-1][1]["owner"] == session.json()["user"]["id"]
    assert (await client.delete("/v1/jobs/private")).status_code == 403
    assert (await client.delete("/v1/session", headers=WRITE)).status_code == 204
    assert (
        await client.get("/v1/jobs", headers={"Cookie": COOKIE + "=" + token})
    ).status_code == 401
    assert (
        await client.post("/v1/session", json={**CREDENTIALS, "username": "Other"}, headers=WRITE)
    ).status_code == 204
    assert (await client.get("/v1/session")).json()["user"]["id"] != session.json()["user"]["id"]


@pytest.mark.anyio
async def test_short_topics_reach_the_private_planner_without_padding(studio):
    client, calls = studio
    (await client.post("/v1/session", json=CREDENTIALS, headers=WRITE)).raise_for_status()
    url = "/v1/jobs/generate"
    for index, topic in enumerate(("DNA", "Pi", "雨", "AI", "ध्वनि")):
        headers = {**WRITE, "Idempotency-Key": f"short-topic-{index}"}
        response = await client.post(url, json={"topic": f" {topic} "}, headers=headers)
        assert response.status_code == 202
        assert calls[-1][1]["details"]["topic"] == topic
        assert Generation.model_validate(calls[-2][1]).planner_request().topic == topic
    prior = len(calls)
    for topic in ("", " \t\n ", "x\x00y", "x" * 2001):
        response = await client.post(url, json={"topic": topic}, headers=headers)
        assert response.status_code == 422
    assert not any(op in {"create", "upload"} for op, _ in calls[prior:])


@pytest.mark.anyio
async def test_language_catalog_submission_and_rejection(studio):
    client, calls = studio
    (await client.post("/v1/session", json=CREDENTIALS, headers=WRITE)).raise_for_status()
    config = (await client.get("/v1/session")).json()["config"]
    assert {lang["code"] for lang in config["languages"]} == set(LANGUAGES)
    topic = "How does the sky look blue?"
    url = "/v1/jobs/generate"
    for language in config["languages"]:
        code = language["code"]
        headers = {**WRITE, "Idempotency-Key": "language-" + code}
        body = {"topic": topic, "language": code}
        response = await client.post(url, json=body, headers=headers)
        assert response.status_code == 202
        source = Generation.model_validate(calls[-2][1])
        assert source.language == source.planner_request().language == code
        assert source.voice == language["default_voice"]
        assert calls[-1][1]["details"] == source.model_dump()
        voices = [v["id"] for v in config["voices"] if v["language"] == code]
        assert voices and voices == list(LANGUAGES[code].voices)
        for voice in voices:
            assert Generation(**body, voice=voice).voice == voice
    count = len(calls)
    for invalid in ({"language": "xx-IN"}, {"language": "mr-IN", "voice": "aparna_en_edtech"}):
        response = await client.post(url, json={**body, **invalid}, headers=headers)
        assert response.status_code == 422
    assert not any(op in {"create", "upload"} for op, _ in calls[count:])


@pytest.mark.anyio
async def test_settings_and_submission_share_contract(studio):
    client, calls = studio
    (await client.post("/v1/session", json=CREDENTIALS, headers=WRITE)).raise_for_status()
    state = (await client.get("/v1/session")).json()
    prefs = state["settings"]
    assert prefs["seconds"] in state["config"]["durations"]
    assert prefs["pace"] in state["config"]["paces"]
    assert prefs["quality"] in state["config"]["qualities"]
    prefs.update(
        seconds=30, pace="brisk", quality="medium", voice=state["config"]["voices"][1]["id"]
    )
    assert (await client.put("/v1/settings", json=prefs, headers=WRITE)).json()["revision"] == 1
    prefs.pop("revision")
    body = {**prefs, "topic": "How do tides work?"}
    post = {**WRITE, "Idempotency-Key": "test-key"}
    url = "/v1/jobs/generate"
    assert (await client.post(url, json=body, headers=WRITE)).status_code == 422
    for key, value in (
        ("voice", "unknown"),
        ("pace", "rapid"),
        ("quality", "unavailable"),
        ("seconds", 4),
        ("owner", "other"),
    ):
        assert (await client.post(url, json={**body, key: value}, headers=post)).status_code == 422
    assert not any(op == "create" for op, _ in calls)
    assert (await client.post(url, json=body, headers=post)).status_code == 202
    op, create = calls[-1]
    assert op == "create" and create["details"] == {**body, "model": DEFAULT_MODEL}
    assert create["key"] == "test-key"
    assert create["owner"] == state["user"]["id"]
    assert prefs["language"] == "en-IN"
    assert calls[-2] == ("payload", {k: v for k, v in create["details"].items() if k != "language"})
    assert Generation.model_validate(calls[-2][1]).planner_request().model == DEFAULT_MODEL
    # An untagged worker payload still recreates its original receipt.
    assert Generation.model_validate(body).planner_request().model_dump() == {
        "topic": body["topic"],
        "seconds": 30,
        "pace": "brisk",
    }
    assert (await client.post("/v1/jobs/new/resume", headers=post)).status_code == 202
    assert calls[-1] == ("resume", dict(owner=create["owner"], id="new", key="test-key"))


@pytest.mark.anyio
async def test_model_preference_round_trip(studio):
    client, calls = studio
    (await client.post("/v1/session", json=CREDENTIALS, headers=WRITE)).raise_for_status()
    url = "/v1/settings"
    prefs = (await client.get(url)).json()
    assert "model" not in prefs
    for model in MODELS:
        saved = await client.put(url, json={**prefs, "model": model}, headers=WRITE)
        saved.raise_for_status()
        prefs = saved.json()
        assert prefs["model"] == model
        assert (await client.get(url)).json() == prefs
        assert (await client.get("/v1/session")).json()["settings"] == prefs
    prior = len(calls)
    invalid = await client.put(url, json={**prefs, "model": "unknown"}, headers=WRITE)
    assert invalid.status_code == 422
    assert not any(op == "savePreferences" for op, _ in calls[prior:])


@pytest.mark.anyio
async def test_model_catalog_matches_private_request_and_planner(studio):
    client, calls = studio
    (await client.post("/v1/session", json=CREDENTIALS, headers=WRITE)).raise_for_status()
    config = (await client.get("/v1/session")).json()["config"]
    assert config["default_model"] == DEFAULT_MODEL
    assert {m["id"]: m["name"] for m in config["models"]} == MODELS
    assert {m["id"] for m in config["models"] if m["provider"] == "cerebras"} == {
        "inkling-2-small",
        "gpt-oss-120b",
        "qwen-3.8-27b",
    }
    assert {m["provider"] for m in config["models"] if m["name"] == "Qwen 3.8 27B"} == {
        "sarvam",
        "cerebras",
    }
    body = {"topic": "How does the sky look blue?", "language": "hi-IN"}
    url = "/v1/jobs/generate"
    for i, model in enumerate(MODELS):
        headers = {**WRITE, "Idempotency-Key": f"lesson-model-{i}"}
        response = await client.post(url, json={**body, "model": model}, headers=headers)
        assert response.status_code == 202
        op, raw = calls[-2]
        assert op == "payload" and raw["model"] == model
        op, queued = calls[-1]
        assert op == "create" and queued["details"]["model"] == model
        lesson = Generation.model_validate(raw).planner_request()
        assert lesson.model == model and lesson.language == "hi-IN"
    prior = len(calls)
    for invalid in ("other", "", None, 42, {"model": DEFAULT_MODEL}):
        response = await client.post(url, json={**body, "model": invalid}, headers=headers)
        assert response.status_code == 422
    assert not any(op in {"create", "upload"} for op, _ in calls[prior:])
