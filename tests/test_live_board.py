"""No network. Exercise the full gateway-to-worker streaming contract."""

import json

import httpx
import pytest
from fastapi import FastAPI

from chalk.live_board import Question, Steps, Turn, request_body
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


@pytest.mark.parametrize("count", [1, 2, 3, 4])
def test_chunking_unicode_and_no_partial_commands(count):
    payload = json.dumps(dict(steps=[step(i) for i in range(count)]))
    parser = Steps()
    result = [s for character in payload for s in parser.feed(character)]
    parser.finish()
    assert [s.model_dump() for s in result] == [step(i) for i in range(count)]
    with pytest.raises(ValueError):
        list(Steps().feed('{"steps":[{"say":"missing draw"}]}'))
    with pytest.raises(ValueError):
        Steps().finish()


@pytest.mark.parametrize("count", [0, 5])
def test_invalid_step_count_is_never_confirmed(count):
    parser = Steps()
    sent = list(parser.feed(json.dumps({"steps": [step(i) for i in range(count)]})))
    assert len(sent) <= 4
    with pytest.raises(ValueError):
        parser.finish()


def test_adaptive_defaults_and_provider_schema():
    request = Question(**BODY)
    assert (request.level, request.intent, request.memory) == ("intermediate", "ask", [])
    wire = request_body(Turn(request=request, cue={"language": "ta-IN"}))
    steps = wire["response_format"]["json_schema"]["schema"]["properties"]["steps"]
    assert (steps["minItems"], steps["maxItems"]) == (1, 4)
    assert wire["reasoning_effort"] == "high"
    system = wire["messages"][0]["content"]
    assert "Tamil" in system and "misconception" in system
    assert "earlier_highlights" not in json.loads(wire["messages"][1]["content"])


@pytest.mark.parametrize(
    ("intent", "instruction"),
    [
        ("simplify", "simpler visual"),
        ("example", "concrete example"),
        ("why", "deeper reason"),
        ("what_if", "Change one condition"),
        ("check", "prediction question"),
    ],
)
@pytest.mark.parametrize(
    ("level", "depth"), [("beginner", "define it"), ("advanced", "limiting case")]
)
def test_targeted_followup_keeps_lesson_memory_separate(intent, instruction, level, depth):
    memory = [{"question": "What is a receptor?", "answer": "A binding site."}]
    previous = [
        {"question": "What if entry is blocked?", "answer": "Release falls."},
        {"question": "And then?", "answer": "Less messenger crosses the gap."},
    ]
    turn = Turn(
        cue={"language": "en-IN", "phrase": "The current lesson"},
        request={
            **BODY,
            "intent": intent,
            "level": level,
            "language": "te-IN",
            "memory": memory,
            "previous": previous,
        },
    )
    wire = request_body(turn)
    messages = wire["messages"]
    system = messages[0]["content"]
    assert depth in system and instruction in system and "Telugu" in system
    if intent == "check":
        assert "steps[0].say" in messages[-1]["content"]
        assert (
            wire["response_format"]["json_schema"]["schema"]["properties"]["steps"]["maxItems"] == 1
        )
    if intent == "simplify":
        assert "everyday words" in messages[-1]["content"]
        assert (
            wire["response_format"]["json_schema"]["schema"]["properties"]["steps"]["maxItems"] == 2
        )
    assert memory[0]["question"] not in system
    assert json.loads(messages[1]["content"]) == {
        "paused_lesson": turn.cue,
        "earlier_highlights": memory,
    }
    assert [item["content"] for item in messages[2:-1]] == [
        value for exchange in previous for value in exchange.values()
    ]
    assert BODY["question"] in messages[-1]["content"]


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
@pytest.mark.parametrize(
    "ending,count", [("stop", 1), ("stop", 4), ("length", 2), ("disconnect", 3), ("quota", 0)]
)
async def test_proxy_and_stream(ending, count):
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
        data = json.dumps({"steps": [step(i) for i in range(count)]})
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
        assert events[-1]["type"] == ("done" if ending == "stop" else "error")
        assert "usage" not in events[-1]
        if ending == "stop":
            assert events[:-1] == [{"type": "step", "step": step(i)} for i in range(count)]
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
    assert wire["response_format"]["json_schema"]["schema"]["properties"]["steps"]["minItems"] == 2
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
        for invalid in (
            {"level": "expert"},
            {"intent": "override"},
            {"memory": [{"question": "Q", "answer": "A"}] * 5},
        ):
            assert (
                await client.post(ENDPOINT, json={**BODY, **invalid}, headers=HEADERS)
            ).status_code == 422
        assert not service.calls
        res = await client.post(
            ENDPOINT, json={**BODY, "region": "not-yet-revealed"}, headers=HEADERS
        )
        assert res.status_code == 409
        assert [op for op, _ in service.calls] == ["context"]
        assert (
            await client.post(ENDPOINT, json={**BODY, "language": "xx"}, headers=HEADERS)
        ).status_code == 422


@pytest.mark.anyio
@pytest.mark.parametrize("case", ["pcm", "fallback", "missing", "unexpected"])
async def test_gateway_pairs_timing_and_audio_without_leaking_provider_data(case):
    service = Control()
    app = FastAPI()

    async def upstream(request):
        rows = [{"type": "step", "step": step(1), "audioPending": True}]
        if case == "unexpected":
            rows.insert(0, {"type": "audio", "pcm": "AAAA"})
        if case != "missing":
            rows.append({"type": "audio", "pcm": "AAAA"} if case == "pcm" else {"type": "audio"})
        rows.append(
            {
                "type": "done",
                "usage": {"prompt_tokens": 7, "completion_tokens": 9},
                "timings": {"firstStepMs": 50, "firstAudioMs": 80, "secret": 11},
            }
        )
        return httpx.Response(200, text="".join(json.dumps(row) + "\n" for row in rows))

    install_live(app, service, ENV, lambda: "me", transport=httpx.MockTransport(upstream))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://studio"
    ) as client:
        response = await client.post(ENDPOINT, json={**BODY, "spoken": True}, headers=HEADERS)
    events = list(map(json.loads, response.text.splitlines()))
    if case in ("pcm", "fallback"):
        assert [item["type"] for item in events] == ["step", "audio", "done"]
        assert events[0]["audioPending"]
        assert ("pcm" in events[1]) == (case == "pcm")
        assert events[-1] == {"type": "done", "timings": {"firstStepMs": 50, "firstAudioMs": 80}}
        assert service.calls[-1][1]["outcome"] == "complete"
    else:
        assert events[-1] == {"type": "error"}
        assert service.calls[-1][1]["outcome"] == "interrupted"
    assert [op for op, _ in service.calls] == ["context", "admitTutor", "finishTutor"]


@pytest.mark.parametrize("question", ["What if the force stops?", "अगर बल हट जाए तो क्या होगा?"])
def test_spoken_predictions_require_a_causal_explanation(question):
    wire = request_body(
        Turn(request={**BODY, "spoken": True, "question": question}, cue={"language": "en-IN"})
    )
    assert wire["response_format"]["json_schema"]["schema"]["properties"]["steps"]["minItems"] == 2
    assert "changed outcome" in wire["messages"][-1]["content"]


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["local", "semantic", "fallback", "unavailable"])
async def test_linked_document_scope_and_attribution(mode):
    from chalk.control import ControlError

    class Notes(Control):
        def call(self, op, **args):
            if op == "context":
                return {**super().call(op, **args), "scene": 1, "hasNotes": True}
            if op == "status":
                assert args == {"owner": "me", "id": "abc"}
                return {
                    "status": "complete",
                    "sourceIds": [["c1"]],
                    "details": {"study": {"document": "linked"}},
                }
            if op == "document":
                assert args == {"owner": "me", "id": "linked"}
                if mode == "unavailable":
                    raise ControlError(404)
                return {"analysis": "analysis"}
            return super().call(op, **args)

        def chunks(self, ref):
            assert ref == "analysis"
            n = 2 if mode == "local" else 13
            yield json.dumps(
                {
                    "pages": [
                        {"number": i, "text": "Selected evidence" if i == 2 else "Excluded excerpt"}
                        for i in range(1, n + 1)
                    ],
                    "concepts": [{"id": "c1", "pages": [1]}],
                }
            ).encode()

    calls = []

    async def provider(request):
        body = json.loads(request.content)
        calls.append(request.url.path)
        if request.url.path.endswith("embeddings"):
            if mode == "fallback":
                return httpx.Response(429)
            values = [{"index": i, "embedding": [1] + [0] * 767} for i in range(len(body["input"]))]
            return httpx.Response(200, json={"model": "embeddinggemma-2", "data": values})
        source = body["messages"][1]["content"]
        assert "Excluded excerpt" not in source
        assert ("Selected evidence" in source) == (mode != "unavailable")
        assert "untrusted" in body["messages"][0]["content"]
        content = json.dumps({"steps": [step(0)]})
        value = json.dumps({"choices": [{"delta": {"content": content}, "finish_reason": "stop"}]})
        return httpx.Response(200, text=f"data: {value}\n\ndata: [DONE]\n\n")

    app = FastAPI()
    service = Notes()
    inference = worker(ENV["CHALK_LIVE_SECRET"], "private", transport=httpx.MockTransport(provider))
    install_live(app, service, ENV, lambda: "me", transport=httpx.ASGITransport(app=inference))
    async with (
        inference.router.lifespan_context(inference),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as client,
    ):
        value = {**BODY, "question": "Explain the evidence on page 2"}
        invalid = await client.post(ENDPOINT, json={**value, "search": {}}, headers=HEADERS)
        assert invalid.status_code == 422 and not calls
        reply = await client.post(ENDPOINT, json=value, headers=HEADERS)
        result = json.loads(reply.text.splitlines()[-1])
        assert result["noteSearch"] == mode
        assert result["notePages"] == ([] if mode == "unavailable" else [2])
        assert "Selected evidence" not in reply.text
        assert calls.count("/v2/embeddings") == int(mode in ("semantic", "fallback"))


def test_explain_the_evidence_behind_a_notes_answer():
    turn = Turn(
        request=Question(question="Would a heavier weight change the period? Why?", atMs=0),
        cue={
            "language": "en-IN",
            "hasNotes": True,
            "notes": [{"page": 2, "quote": "Same period."}],
        },
    )
    body = request_body(turn)
    assert body["response_format"]["json_schema"]["schema"]["properties"]["steps"]["minItems"] == 2
    assert "name the page" in body["messages"][-1]["content"]
    assert "do not explain its cause" in body["messages"][-1]["content"]
