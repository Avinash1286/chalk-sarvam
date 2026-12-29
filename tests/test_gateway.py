"""The gateway must never expose a storage URL or a service credential."""

import hashlib
import json

import httpx
import pytest

from chalk.control import Control, ControlError, sha
from chalk.gateway import create_app

API = "a" * 40
ENV = {
    "CHALK_API_TOKEN": API,
    "CHALK_EXTRA_TOKENS": "b" * 40,
    "CHALK_GATEWAY_SECRET": "g" * 40,
    "CHALK_CONVEX_SITE": "https://control.invalid",
    "CHALK_CONVEX_URL": "https://files.invalid",
}
AUTH = {"Authorization": f"Bearer {API}"}
JOB = "/v1/jobs/123"
MOVIE = b"0123456789abcdef"
OWNER = hashlib.sha256(API.encode()).hexdigest()


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def studio(anyio_backend, session_store):
    calls = []
    row = dict(id="123", status="running", segments=[], totalSeconds=4)

    def send(request):
        path = request.url.path
        calls.append(path)
        if request.url.host == "files.invalid":
            assert "authorization" not in request.headers
            if path == "/upload":
                assert request.headers["Digest"] == "sha-256=" + sha(request.content)
                return httpx.Response(200, json={"storageId": "private-file"})
            return httpx.Response(200, content=MOVIE)
        assert request.headers["Authorization"] == "Bearer " + ENV["CHALK_GATEWAY_SECRET"]
        body = json.loads(request.content)
        if path in (
            "/internal/issueSession",
            "/internal/session",
            "/internal/consumeSession",
            "/internal/revokeSessions",
        ):
            return session_store(path.split("/")[-1], body)
        if body.get("owner", OWNER) != OWNER:
            return httpx.Response(404)
        if path == "/internal/upload":
            return httpx.Response(200, json={"url": "https://files.invalid/upload"})
        if path == "/internal/create":
            assert body["source"]["storageId"] == "private-file" and body["key"] == "once"
            assert body["kind"] == "render"
            return httpx.Response(200, json={"id": "123", "status": "queued"})
        if path == "/internal/file":
            if row["status"] == "cancelled":
                return httpx.Response(404)
            return httpx.Response(
                200,
                json=dict(url="https://files.invalid/private", size=len(MOVIE), sha256=sha(MOVIE)),
            )
        if path == "/internal/cancel":
            row["status"] = "cancelled"
        if path == "/internal/context":
            assert body == {"owner": OWNER, "id": "123", "atMs": 1500}
            if not row["segments"]:
                return httpx.Response(409)
            return httpx.Response(200, json={"scene": 1, "atMs": 1500})
        if path in {
            "/internal/revision",
            "/internal/recordActivity",
            "/internal/reviewCard",
            "/internal/forgetCard",
        }:
            return httpx.Response(200, json=body)
        return httpx.Response(200, json=row)

    control = Control(ENV, "gateway", transport=httpx.MockTransport(send))
    app = create_app(ENV, control=control)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test", follow_redirects=True
        ) as client,
    ):
        yield client, row, calls


@pytest.mark.anyio
async def test_cache_only_successful_versioned_studio_bundles(tmp_path, monkeypatch):
    monkeypatch.setattr("chalk.gateway.STUDIO", tmp_path)
    (tmp_path / "assets").mkdir()
    for name in ("index.html", "assets/board-F1a_b-2Q.js", "assets/plain.js"):
        (tmp_path / name).write_text("studio", encoding="utf-8")
    app = create_app(ENV)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        bundle = await client.get("/assets/board-F1a_b-2Q.js")
        assert bundle.headers["cache-control"] == "private, max-age=31536000, immutable"
        for path in ("/", "/assets/plain.js", "/assets/missing-aabbccdd.js", "/v1/auth/config"):
            assert (await client.get(path)).headers["cache-control"] == "private, no-store"


@pytest.mark.anyio
async def test_opting_out_and_private_upload(studio):
    client, _, calls = studio
    assert (await client.get(JOB)).status_code == 401
    headers = {**AUTH, "Idempotency-Key": "once"}
    assert (
        await client.post("/v1/jobs/generate", json={"topic": "Where is Mars?"}, headers=headers)
    ).status_code == 403
    assert (
        await client.post("/v1/jobs/render", content=b"invalid", headers=headers)
    ).status_code == 415
    assert not calls
    headers["Content-Type"] = "application/zip"
    response = await client.post("/v1/jobs/render", content=b"PK\x03\x04test", headers=headers)
    assert response.status_code == 202 and response.json() == {"id": "123", "status": "queued"}
    assert calls == ["/internal/upload", "/upload", "/internal/create"]


@pytest.mark.anyio
async def test_tickets_scope_and_cancellation(studio):
    client, _, _ = studio
    ticket = (await client.post(JOB + "/tickets", headers=AUTH)).json()["path"]
    assert API not in ticket
    assert (await client.get(ticket)).status_code == 200
    assert (await client.get(ticket)).status_code == 401
    assert (await client.get(JOB)).status_code == 200
    assert (await client.get(JOB + "/context?atMs=1500")).status_code == 401
    assert (await client.get("/v1/jobs/456")).status_code == 401
    assert (await client.delete(JOB)).status_code == 401
    assert (
        await client.get(JOB, headers={"authorization": "Bearer " + "b" * 40})
    ).status_code == 404
    assert (await client.get(JOB + "/lesson.mp4")).status_code == 200
    assert (await client.delete(JOB, headers=AUTH)).json()["status"] == "cancelled"
    assert (await client.get(JOB + "/lesson.mp4")).status_code == 404
    assert (await client.get(JOB + "/index.m3u8")).status_code == 410
    assert (await client.post(JOB + "/tickets", headers=AUTH)).status_code == 410


@pytest.mark.anyio
async def test_context_requires_owner_and_a_published_pause_point(studio):
    client, row, calls = studio
    url = JOB + "/context?atMs="
    assert (await client.get(url + "1500")).status_code == 401
    assert (await client.get(url + "-1", headers=AUTH)).status_code == 422
    assert (await client.get(url + "1.2", headers=AUTH)).status_code == 422
    assert not calls
    other = {"Authorization": "Bearer " + "b" * 40}
    assert (await client.get(url + "1500", headers=other)).status_code == 404
    assert (await client.get(url + "1500", headers=AUTH)).status_code == 409
    row["segments"] = [3]
    response = await client.get(url + "1500", headers=AUTH)
    assert response.json() == {"scene": 1, "atMs": 1500, "tutor": False}
    assert response.headers["cache-control"] == "private, no-store"


@pytest.mark.anyio
async def test_revision_is_owner_only_and_records_no_conversation(studio):
    client, _, calls = studio
    headers = {**AUTH, "Idempotency-Key": "once"}
    url = JOB + "/revision"
    payload = {"kind": "practice", "atMs": 2040, "result": "again", "concept": "c2"}
    assert (await client.get("/v1/revision")).status_code == 401
    assert (await client.post(url, json=payload, headers=AUTH)).status_code == 422
    for extra in ({"owner": "x"}, {"answer": "text"}, {"atMs": True}, {"concept": "question"}):
        assert (await client.post(url, json=payload | extra, headers=headers)).status_code == 422
    assert not calls
    digest = hashlib.sha256(b"once").hexdigest()
    saved = await client.post(url, json=payload, headers=headers)
    assert saved.json() == {**payload, "id": "123", "owner": OWNER, "key": digest}
    assert saved.headers["cache-control"] == "private, no-store"
    for event in (
        {"kind": "scene"},
        {"kind": "doubt", "atMs": 56},
        {"kind": "teachback", "atMs": 88, "result": "known"},
        {"kind": "match", "atMs": 253, "result": "again"},
    ):
        assert (await client.post(url, json=event, headers=headers)).status_code == 200
    page = await client.get("/v1/revision?cursor=next", headers=AUTH)
    assert page.json() == {"owner": OWNER, "cursor": "next"}
    review = {"result": "known", "attempts": 2}
    rated = await client.put("/v1/revision/card", json=review, headers=headers)
    assert rated.json() == {**review, "owner": OWNER, "key": digest, "id": "card"}
    assert (await client.delete("/v1/revision/card", headers=AUTH)).json() == {
        "id": "card",
        "owner": OWNER,
    }
    ticket = (await client.post(JOB + "/tickets", headers=AUTH)).json()["path"]
    assert (await client.get(ticket)).status_code == 200
    assert (await client.get("/v1/revision")).status_code == 401
    assert (
        await client.post(url, json=payload, headers={"Idempotency-Key": "once"})
    ).status_code == 401


@pytest.mark.anyio
async def test_growing_playlist_and_private_segments(studio):
    client, row, _ = studio
    url = JOB + "/index.m3u8"
    assert (await client.get(url, headers=AUTH)).status_code == 425
    row["segments"] = [3]
    live = await client.get(url, headers=AUTH)
    assert live.text.startswith("#EXTM3U") and live.text.endswith("segments/0.ts\n")
    assert "no-store" in live.headers["cache-control"] and "files.invalid" not in live.text
    assert "ENDLIST" not in live.text
    row.update(segments=[3, 0.84, 3], provisional=True, totalSeconds=6, streamPlayable=False)
    assert (await client.get(JOB, headers=AUTH)).json()["streamPlayable"] is False
    prefix = await client.get(url, headers=AUTH)
    assert prefix.text.startswith(live.text)
    assert "#EXT-X-TARGETDURATION:3" in prefix.text
    assert "#EXTINF:0.840000,\nsegments/1.ts" in prefix.text
    row.update(provisional=False, totalSeconds=7.04, streamPlayable=True)
    assert (await client.get(JOB, headers=AUTH)).json()["streamPlayable"] is True
    assert (await client.get(url, headers=AUTH)).text == prefix.text
    row.update(segments=[3, 0.84, 3, 0.20], status="complete")
    final = await client.get(url, headers=AUTH)
    assert final.text.startswith(prefix.text)
    assert final.text.endswith("segments/3.ts\n#EXT-X-ENDLIST\n")
    assert (await client.get(JOB + "/segments/1.ts")).status_code == 401
    assert (await client.get(JOB + "/segments/1.ts", headers=AUTH)).content == MOVIE
    assert (await client.get(JOB + "/segments/-1.ts", headers=AUTH)).status_code == 404


@pytest.mark.anyio
async def test_mp4_single_range_suffix_and_unsatisfiable(studio):
    client, _, calls = studio
    url = JOB + "/lesson.mp4"
    assert (await client.head(url, headers=AUTH)).headers["content-length"] == "16"
    for spec, expected in [("2-6", MOVIE[2:7]), ("12-", MOVIE[12:]), ("-3", MOVIE[-3:])]:
        response = await client.get(url, headers={**AUTH, "Range": "bytes=" + spec})
        assert response.status_code == 206 and response.content == expected
        assert response.headers["content-range"].endswith("/16")
    assert (await client.get(url, headers={**AUTH, "Range": "bytes=50-"})).status_code == 416
    assert calls.count("/private") == 1 and calls.count("/internal/file") == 5


@pytest.mark.parametrize(
    "url,size,hash_value",
    [
        ("https://untrusted.invalid/x", len(MOVIE), sha(MOVIE)),
        ("https://files.invalid/x", len(MOVIE) - 1, sha(MOVIE)),
        ("https://files.invalid/x", len(MOVIE), sha(b"bad")),
    ],
)
def test_invalid_media_is_never_released(url, size, hash_value):
    def send(request):
        assert request.url.host == "files.invalid"
        return httpx.Response(200, content=MOVIE)

    client = Control(ENV, "gateway", transport=httpx.MockTransport(send))
    with pytest.raises(ControlError):
        b"".join(client.chunks(dict(url=url, size=size, sha256=hash_value)))
    client.close()


def test_worker_retries_missing_playback_ack_only_for_the_same_lease(monkeypatch):
    calls = []
    monkeypatch.setattr("chalk.control.time.sleep", lambda _: None)

    def send(request):
        assert request.url.path == "/internal/playable"
        assert request.headers["Authorization"] == "Bearer " + "w" * 40
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            raise httpx.ReadTimeout("acknowledgement lost")
        if len(calls) == 2:
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(409)

    env = {**ENV, "CHALK_WORKER_SECRET": "w" * 40}
    worker = Control(env, "worker", transport=httpx.MockTransport(send))
    lease = {"id": "123", "lease": "current"}
    try:
        assert worker.call("playable", **lease) == {"ok": True}
        with pytest.raises(ControlError) as conflict:
            worker.call("playable", **lease)
        assert conflict.value.status == 409
        assert calls == [lease, lease, lease]
    finally:
        worker.close()
