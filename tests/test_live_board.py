"""No network. Exercise the full gateway-to-worker streaming contract."""

import json

import httpx
import pytest
from fastapi import FastAPI

from chalk.live_board import Steps, Turn, request_body
from chalk.live_gateway import install_live
from chalk.live_worker import worker

ENV = {"CHALK_ENABLE_LIVE": "1", "CHALK_LIVE_SECRET": "s" * 48}
HEADERS = {"X-Chalk-Request": "studio-v1", "Idempotency-Key": "attempt1"}
BODY = {"question": "What changed?", "atMs": 2000}
ENDPOINT = "/v1/jobs/abc/tutor"


def step(i):
    return dict(
        heading="तंत्रिका " + str(i),
        say='Bracket } and " quotes',
        draw=[dict(kind="arrow", color="blue", points=[20, 50, 90, 80], text="")],
    )


def test_chunking_unicode_and_no_partial_commands():
    payload = json.dumps(dict(steps=[step(i) for i in range(3)]))
    parser = Steps()
    result = [s for character in payload for s in parser.feed(character)]
    parser.finish()
    assert [s.model_dump() for s in result] == [step(i) for i in range(3)]
    with pytest.raises(ValueError):
        list(Steps().feed('{"steps":[{"say":"missing draw"}]}'))
    with pytest.raises(ValueError):
        Steps().finish()


class Control:
    def __init__(self):
        self.calls = []

    def call(self, op, **args):
        self.calls.append((op, args))
        if op == "context":
            assert args == dict(owner="me", id="abc", atMs=2000)
            return {"language": "hi-IN", "phrase": "A trusted scene"}
        if op == "admitTutor":
            return "receipt"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize("ending", ["stop", "length", "disconnect", "quota"])
async def test_proxy_and_stream(ending):
    attempts = []

    async def provider(request):
        attempts.append(request)
        assert request.headers["api-subscription-key"] == "private"
        wire = json.loads(request.content)
        assert "A trusted scene" in wire["messages"][1]["content"]
        assert wire["messages"][-1]["content"] == BODY["question"]
        assert "max_tokens" not in wire and wire["stream"]
        assert wire["response_format"]["json_schema"]["strict"]
        if ending == "quota":
            return httpx.Response(429, text="private")
        data = json.dumps({"steps": [step(i) for i in range(3)]})
        rows = [
            {"choices": [{"delta": {"content": data}}]},
            {
                "choices": [{"finish_reason": ending}],
                "usage": {"prompt_tokens": 230, "completion_tokens": 200},
            },
        ]
        content = "".join("data: " + json.dumps(row) + "\n\n" for row in rows)
        return httpx.Response(
            200, text=content + ("data: [DONE]\n\n" if ending != "disconnect" else "")
        )

    app = FastAPI()
    service = Control()
    inference = worker(ENV["CHALK_LIVE_SECRET"], "private", transport=httpx.MockTransport(provider))
    transport = httpx.ASGITransport(app=inference)
    install_live(app, service, ENV, lambda: "me", transport=transport)
    async with (
        inference.router.lifespan_context(inference),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as client,
    ):
        assert (
            await client.post(
                ENDPOINT, json=BODY, headers={**HEADERS, "Origin": "http://elsewhere"}
            )
        ).status_code == 403
        assert (
            await client.post(ENDPOINT, json={**BODY, "cue": {}}, headers=HEADERS)
        ).status_code == 422
        assert not attempts and not service.calls
        response = await client.post(ENDPOINT, json=BODY, headers=HEADERS)
        assert "private" not in response.text and ENV["CHALK_LIVE_SECRET"] not in response.text
        assert len(attempts) == 1
        events = list(map(json.loads, response.text.splitlines()))
        assert events[-1] == {"type": "done" if ending == "stop" else "error"}
        if ending == "stop":
            assert events[0] == {"type": "step", "step": step(0)}
            assert service.calls[-1][1]["inputTokens"] == 230
        assert [op for op, _ in service.calls] == ["context", "admitTutor", "finishTutor"]
        assert service.calls[-1][1]["outcome"] == (
            "complete" if ending == "stop" else "interrupted"
        )


def test_question_points_only_at_trusted_parts_and_retains_the_original_language():
    cue = {"title": "A cell", "language": "bn-IN", "selected": {"id": "k", "label": "Calcium"}}
    turn = Turn(
        cue=cue,
        request={
            "language": "hi-IN",
            "atMs": 500,
            "region": "k",
            "previous": [{"question": "What if entry is blocked?", "answer": "The channel…"}],
            "question": "Can you simplify this?",
        },
    )
    wire = request_body(turn)
    last = wire["messages"][-1]["content"]
    assert "Calcium" in last and "What if entry is blocked?" in last
    assert "Hindi" in last and "Devanagari" in last
    assert turn.cue["language"] == "bn-IN"


@pytest.mark.anyio
async def test_unseen_or_unknown_region_cannot_spend():
    app = FastAPI()
    service = Control()
    install_live(app, service, ENV, lambda: "me")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://studio"
    ) as client:
        res = await client.post(
            ENDPOINT, json={**BODY, "region": "not-yet-revealed"}, headers=HEADERS
        )
        assert res.status_code == 409
        assert [op for op, _ in service.calls] == ["context"]
        assert (
            await client.post(ENDPOINT, json={**BODY, "language": "xx"}, headers=HEADERS)
        ).status_code == 422
