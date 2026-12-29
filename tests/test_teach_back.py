"""Owner transcript -> tutor -> spoken drawing -> grounded review, offline."""

import json

import httpx
import pytest
from fastapi import FastAPI

from chalk.live_board import Feedback, Question, Turn, request_body
from chalk.live_gateway import install_live
from chalk.live_worker import worker
from chalk.models import CEREBRAS_ENDPOINT

ENV = {"CHALK_ENABLE_LIVE": "1", "CHALK_LIVE_SECRET": "s" * 48}
HEADERS = {"X-Chalk-Request": "studio-v1", "Idempotency-Key": "attempt1"}
URL = "/v1/jobs/abc/tutor"
BODY = {"intent": "teach_back", "question": "The spoon bends in water.", "atMs": 0}
LINES = [
    dict(scene=1, atMs=420, endMs=1600, text="The spoon looks bent."),
    dict(scene=2, atMs=1810, endMs=3600, text="Light bends at the water surface."),
]
STEP = {
    "heading": "Light",
    "say": "The light changes direction where it meets the air.",
    "draw": [{"kind": "line", "color": "blue", "points": [45, 300, 870, 300], "text": ""}],
}
FEEDBACK = {
    "strength": "You noticed a bend.",
    "misconception": "The light bends, but the spoon remains straight.",
    "omission": "",
    "retry": "What changes direction at the surface?",
    "line": 2,
}


class Control:
    def __init__(self):
        self.calls = []
        self.lines = LINES

    def call(self, op, **args):
        self.calls.append((op, args))
        if op == "context":
            assert args == dict(owner="learner", id="abc", atMs=0, teachBack=True)
            return {"language": "en-IN", "title": "Spoon", "lines": self.lines}
        if op == "admitTutor":
            return "opaque"
        assert op == "finishTutor"


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_retry_isolated_from_live_questions_and_grounded_in_lesson_and_notes():
    turn = Turn(
        request={
            **BODY,
            "language": "hi-IN",
        },
        cue={
            "title": "Spoon",
            "language": "en-IN",
            "lines": LINES,
            "notes": [{"page": 1, "quote": "A submerged object."}],
        },
    )
    body = request_body(turn)
    assert body["model"] == "inkling-2-small"
    assert "max_tokens" not in body
    schema = body["response_format"]["json_schema"]["schema"]["properties"]
    assert list(schema) == ["steps", "feedback"]
    assert schema["feedback"]["properties"]["line"]["maximum"] == 2
    system, source = body["messages"]
    assert "Hindi" in system["content"] and "misconception" in system["content"]
    assert "A correct first step" in system["content"]
    assert "ALL steps and feedback" in system["content"]
    assert "हिन्दी" in system["content"]
    assert "My first answer" not in system["content"]
    material = json.loads(source["content"])
    assert "हिन्दी" in material.pop("reply_in")
    assert material == {
        "title": "Spoon",
        "lesson": {"1": LINES[0]["text"], "2": LINES[1]["text"]},
        "current_attempt": BODY["question"],
        "pdf_excerpts": turn.cue["notes"],
    }
    with pytest.raises(ValueError):
        Question(**BODY, previous=[{"question": "old misconception", "answer": "old feedback"}])
    with pytest.raises(ValueError):
        Question(**BODY, region="label")
    with pytest.raises(ValueError):
        Question(**BODY, memory=[{"question": "private", "answer": "private"}])


@pytest.mark.parametrize("heading", ["Refraction", ""])
def test_auto_teach_back_targets_the_paused_concept_and_keeps_all_citation_numbers(heading):
    turn = Turn(
        request={**BODY, "atMs": 2300, "level": "auto"},
        cue={
            "title": "Spoon",
            "language": "en-IN",
            "lines": LINES,
            "scene": 2,
            "heading": heading,
            "atMs": 2300,
        },
    )
    system, source = request_body(turn)["messages"]
    assert "never penalize omitted details from other scenes" in system["content"]
    assert "Match feedback to the depth" in system["content"]
    material = json.loads(source["content"])
    assert material["scene_focus"] == {
        "topic": heading or "Spoon",
        "scene": 2,
        "atMs": 2300,
        "lines": [2],
    }
    assert material["lesson"] == {"1": LINES[0]["text"], "2": LINES[1]["text"]}
    assert material["current_attempt"] == BODY["question"]


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["normal", "feedback_first", "bad_line", "blank", "unfinished"])
async def test_teach_back_single_spoken_turn(monkeypatch, mode):
    calls, spoken = [], []

    class Voice:
        def __init__(self, key, language, speaker):
            assert language == "en-IN"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def say(self, text):
            spoken.append(text)
            yield b"ab"

    monkeypatch.setattr("chalk.live_voice.Voice", Voice)

    async def provider(request):
        calls.append(request)
        assert str(request.url) == CEREBRAS_ENDPOINT
        assert request.headers["authorization"] == "Bearer private-ink"
        assert "api-subscription-key" not in request.headers
        feedback = dict(
            verdict="incorrect_claim",
            strength=FEEDBACK["strength"],
            focus=FEEDBACK["misconception"],
            line=FEEDBACK["line"],
            retry=FEEDBACK["retry"],
        )
        if mode == "bad_line":
            feedback["line"] = 30
        if mode == "blank":
            feedback["focus"] = ""
        content = {"steps": [STEP], "feedback": feedback}
        if mode == "feedback_first":
            content = {"feedback": feedback, "steps": [STEP]}
        data = json.dumps(content)
        rows = [
            {"choices": [{"delta": {"content": data[:112]}}]},
            {"choices": [{"delta": {"content": data[112:]}}]},
            {
                "choices": [{"finish_reason": "length" if mode == "unfinished" else "stop"}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 160},
            },
        ]
        stream = "".join("data: " + json.dumps(row) + "\n\n" for row in rows)
        return httpx.Response(200, text=stream + "data: [DONE]\n\n")

    app = FastAPI()
    service = Control()
    inference = worker(
        ENV["CHALK_LIVE_SECRET"],
        "private",
        cerebras_key="private-ink",
        transport=httpx.MockTransport(provider),
    )
    install_live(app, service, ENV, lambda: "learner", transport=httpx.ASGITransport(app=inference))
    async with (
        inference.router.lifespan_context(inference),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio", headers=HEADERS
        ) as client,
    ):
        assert (await client.post(URL, json={**BODY, "lines": LINES})).status_code == 422
        service.lines = []
        assert (await client.post(URL, json=BODY)).status_code == 409
        assert not calls and [op for op, _ in service.calls] == ["context"]
        service.lines = LINES
        response = await client.post(URL, json={**BODY, "spoken": True})
    events = list(map(json.loads, response.text.splitlines()))
    assert len(calls) == 1
    assert [op for op, _ in service.calls] == ["context", "context", "admitTutor", "finishTutor"]
    completed = mode in ("normal", "feedback_first")
    assert service.calls[-1][1]["outcome"] == ("complete" if completed else "interrupted")
    if not completed:
        assert events[-1] == {"type": "error"}
        assert "feedback" not in response.text
        return
    assert spoken == [STEP["say"]]
    assert [event["type"] for event in events] == ["step", "audio", "done"]
    assert events[0]["step"] == STEP and events[1]["pcm"]
    assert events[-1]["feedback"] == {
        **{k: v for k, v in FEEDBACK.items() if k != "line"},
        "source": LINES[1],
    }
    assert "private" not in response.text and LINES[0]["text"] not in response.text
    assert "usage" not in events[-1]


@pytest.mark.parametrize(
    ("verdict", "slot"),
    [
        ("understood", "strength"),
        ("missing_link", "omission"),
        ("unrelated", "omission"),
        ("incorrect_claim", "misconception"),
    ],
)
def test_feedback_preserves_one_teaching_focus(verdict, slot):
    item = Feedback(
        verdict=verdict,
        strength="",
        focus="Link calcium to vesicle fusion.",
        line=1,
        retry="What changes?",
    )
    visible = item.for_player()
    assert visible[slot] == item.focus
    assert sum(bool(visible[k]) for k in ("strength", "omission", "misconception")) == 1
    assert "verdict" not in visible and "line" not in visible
