import json
from unittest.mock import Mock

import httpx
import pytest
from fastapi import FastAPI

from chalk.learning_agent import gateway
from chalk.learning_agent.client import AgentTurn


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
