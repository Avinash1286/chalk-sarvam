import asyncio
import json
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI

from chalk.learning_agent import gateway
from chalk.learning_agent.client import AgentCall, AgentTurn


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_private_stream_and_reset(monkeypatch):
    app = FastAPI()
    saved = []

    def call(op, **body):
        assert body["owner"] == "learner"
        saved.append((op, body))
        return dict(session="private_session", epoch=0, history=[])

    class Client:
        def __init__(self, secret):
            assert secret == "private_key"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def turn(self, session, text, key, on_delta):
            assert session == "private_session"
            await on_delta("Try ")
            await on_delta("it")
            return AgentTurn("turn", "completed", "Try it", usage={"inputTokens": 12})

        async def delete_session(self, session):
            assert session == "private_session"

    monkeypatch.setattr(gateway, "AgentClient", Client)
    env = dict(
        CHALK_ENABLE_COACH="1", CHALK_COACH_AGENT_ID="abc", CHALK_COACH_API_KEY="private_key"
    )
    gateway.install_coach(app, Mock(call=call), env, lambda: "learner")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://test"
    ) as c:
        assert (await c.get("/v1/coach")).json()["history"] == []
        r = await c.post(
            "/v1/coach/turn", headers={"Idempotency-Key": "new"}, json={"message": "why?"}
        )
        assert "private" not in r.text
        assert [json.loads(x)["type"] for x in r.text.splitlines()] == ["text", "text", "done"]
        assert saved[-1][1]["input"] == 12 and saved[-1][1]["reply"] == "Try it"
        assert (await c.delete("/v1/coach")).status_code == 204
        assert saved[-1][1]["success"]


@pytest.mark.anyio
async def test_disabled_does_not_call_or_accept_sessions():
    app = FastAPI()
    service = Mock()
    gateway.install_coach(app, service, {}, lambda: "learner")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://test"
    ) as c:
        assert (await c.get("/v1/coach")).json()["enabled"] is False
        r = await c.post(
            "/v1/coach/turn", headers={"Idempotency-Key": "new"}, json={"message": "hello"}
        )
        assert r.status_code == 403
        service.call.assert_not_called()


def _coach(monkeypatch, client, saved, *, fail_context=False):
    def call(op, **params):
        saved.append((op, params))
        if op == "learningSnapshot" and fail_context:
            raise gateway.ControlError()
        return {"session": "private_session"} if op == "coachBegin" else {}

    app = FastAPI()
    monkeypatch.setattr(gateway, "AgentClient", client)
    env = dict(
        CHALK_ENABLE_COACH="1", CHALK_COACH_AGENT_ID="abc", CHALK_COACH_API_KEY="private_key"
    )
    gateway.install_coach(app, Mock(call=call), env, lambda: "learner")
    return app


@pytest.mark.anyio
async def test_snapshot_failure_releases_turn_without_contacting_provider(monkeypatch):
    saved = []
    client = Mock()
    app = _coach(monkeypatch, client, saved, fail_context=True)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://test"
    ) as c:
        r = await c.post(
            "/v1/coach/turn", headers={"Idempotency-Key": "lease"}, json={"message": "why?"}
        )
        assert [json.loads(x)["type"] for x in r.text.splitlines()] == ["error"]
    assert [op for op, _ in saved] == ["coachBegin", "learningSnapshot", "coachFinish"]
    assert saved[0][1]["key"] == saved[-1][1]["key"]
    assert saved[-1][1]["success"] is False
    client.assert_not_called()


@pytest.mark.anyio
@pytest.mark.parametrize("preamble", ["Checking your library. ", ""])
async def test_poll_reconciles_a_partial_answer_after_tool_results(monkeypatch, preamble):
    saved, calls = [], []
    final = "Your next lesson is optics."

    class Client:
        def __init__(self, secret):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def turn(self, session, text, key, on_delta):
            calls.append("turn")
            if preamble:
                await on_delta(preamble)
            tool = AgentCall("request", "action", "find_lessons", {})
            return AgentTurn("first", "requires_action", preamble, [tool])

        async def results(self, session, turn, rid, outputs, on_delta):
            calls.append("results")
            await on_delta("Your")
            return AgentTurn("last", "in_progress", "Your")

        async def poll(self, session, turn):
            assert turn == "last"
            calls.append("poll")
            return AgentTurn("last", "completed", final)

    app = _coach(monkeypatch, Client, saved)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://test"
    ) as c:
        r = await c.post(
            "/v1/coach/turn", headers={"Idempotency-Key": "poll"}, json={"message": "what next?"}
        )
        events = [json.loads(x) for x in r.text.splitlines()]
    assert calls == ["turn", "results", "poll"]
    assert events[-1] == {"type": "done"}
    if preamble:
        assert events[-2] == {"type": "replace", "text": final}
    else:
        assert events[-2] == {"type": "text", "text": " next lesson is optics."}
    assert saved[-1][1]["reply"] == final
    assert saved[-1][1]["success"]


@pytest.mark.anyio
async def test_disconnected_stream_cancels_once_and_releases_turn(monkeypatch):
    saved = []
    disconnected = asyncio.Event()
    client = AsyncMock()

    async def pending(session, text, key, on_delta):
        await on_delta("Partial")
        await asyncio.Event().wait()

    client.turn.side_effect = pending
    manager = AsyncMock()
    manager.__aenter__.return_value = client
    app = _coach(monkeypatch, Mock(return_value=manager), saved)
    request = {"type": "http.request", "body": b'{"message":"hello"}'}

    async def receive():
        nonlocal request
        if request:
            chunk, request = request, None
            return chunk
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if b"Partial" in message.get("body", b""):
            disconnected.set()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "method": "POST",
        "path": "/v1/coach/turn",
        "query_string": b"",
        "headers": [(b"content-type", b"application/json"), (b"idempotency-key", b"cancel")],
    }
    async with asyncio.timeout(4):
        await app(scope, receive, send)
    client.turn.assert_awaited_once()
    client.cancel.assert_awaited_once_with("private_session", saved[0][1]["key"])
    assert saved[-1][0] == "coachFinish"
    assert saved[-1][1]["success"] is False
    assert "reply" not in saved[-1][1]
