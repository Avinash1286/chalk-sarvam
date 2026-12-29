import json
from unittest.mock import Mock

import httpx
import pytest
from fastapi import FastAPI

from chalk.learning_agent import gateway
from chalk.learning_agent.client import AgentError, AgentTurn


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize("scenario", ["success", "unmatched", "cleanup"])
async def test_note_turn_is_temporary_and_never_reuses_regular_chat(monkeypatch, scenario):
    app = FastAPI()
    saved = []
    events = []
    evidence = {
        "concepts": []
        if scenario == "unmatched"
        else [{"title": "Light", "summary": "A shadow", "pages": [2]}]
    }

    def call(op, **body):
        assert body["owner"] == "learner"
        saved.append((op, body))
        return dict(session="regular", epoch=3, temporary="previous")

    def notes(service, owner, document, message):
        assert (owner, document, message) == ("learner", "notes", "Explain page 2")
        return evidence

    class Client:
        def __init__(self, secret):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def delete_session(self, session):
            events.append(("delete", session))
            if scenario == "cleanup" and session == "ephemeral":
                raise AgentError()

        async def create_session(self, agent, user, key):
            events.append(("create", agent))
            return "ephemeral"

        async def turn(self, session, text, key, on_delta):
            events.append(("turn", session))
            assert "A shadow" in text and "ephemeral" not in text
            await on_delta("From page 2")
            return AgentTurn("turn", "completed", "From page 2", usage={"inputTokens": 12})

    monkeypatch.setattr(gateway, "get_notes", notes)
    monkeypatch.setattr(gateway, "AgentClient", Client)
    env = dict(CHALK_ENABLE_COACH="1", CHALK_COACH_AGENT_ID="abc", CHALK_COACH_API_KEY="test")
    gateway.install_coach(app, Mock(call=call), env, lambda: "learner")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://test"
    ) as c:
        r = await c.post(
            "/v1/coach/turn",
            headers={"Idempotency-Key": "private"},
            json={"documentId": "notes", "message": "Explain page 2"},
        )
    body = [json.loads(line) for line in r.text.splitlines()]
    assert body[0] == {"type": "notes", "evidence": evidence}
    op, record = saved[-1]
    assert op == "coachFinish" and "message" not in record and "reply" not in record
    if scenario == "unmatched":
        assert not events and not record["success"]
        return
    assert events == [
        ("delete", "previous"),
        ("create", "abc"),
        ("turn", "ephemeral"),
        ("delete", "ephemeral"),
    ]
    assert saved[-2][0] == "coachBind" and saved[-2][1]["temporary"]
    assert record["success"] and record["cleaned"] == (scenario == "success")
    assert any(item["type"] == "notice" for item in body) == (scenario == "cleanup")
    assert body[-1]["type"] == "done"
