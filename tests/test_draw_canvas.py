"""Private live whiteboard. All transport, model and audio are local test doubles."""

import json

import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from chalk import live_voice
from chalk.live_board import Question, Turn, request_body
from chalk.live_canvas import CanvasSteps, Snapshot
from chalk.live_gateway import install_live
from chalk.live_worker import worker
from chalk.models import CEREBRAS_ENDPOINT

BOARD = {
    "title": "Sending a signal",
    "focus": "m1",
    "marks": [
        dict(id="m0", kind="contour", x=-435, y=336, w=230, h=64),
        dict(id="m1", kind="text", text="Synaptic cleft", x=240, y=-30, w=152, h=32),
        dict(id="m2", kind="text", text="Receiving neuron", x=350, y=525, w=164, h=32),
        dict(id="m3", kind="arrow", x=50, y=150, w=130, h=0, direction="right", color="violet"),
    ],
}
ASK = dict(question="What happens here?", atMs=2100, canvas=True)


def mark(kind, *points, text="", color="blue"):
    return dict(kind=kind, color=color, text=text, points=list(points))


def step(*draw, say="Watch the gap.", targets=()):
    return dict(heading="The gap", say=say, targets=list(targets), draw=list(draw))


def compile_frames(steps, *, board=BOARD, extend=True, reorder=False):
    parser = CanvasSteps(ASK["question"], Snapshot.model_validate(board) if board else None)
    title = 'Diagram } "A" हिन्दी'
    plan = dict(extend=extend, title=title, steps=steps)
    if reorder:
        plan = dict(steps=steps, title=title, extend=extend)
    # A single character at a time, including escaped quotes and braces.
    data = json.dumps(plan)
    frames = [s for char in data[:-1] for s in parser.feed(char)]
    assert bool(frames) == (not reorder)
    frames.extend(parser.feed(data[-1:]))
    frames.extend(parser.finish())
    assert all(s.title == title for s in frames)
    return frames


@pytest.mark.parametrize("reorder", [True, False])
def test_followup_focus_dedup_aliases_previous_and_highlight_only(reorder):
    frames = compile_frames(
        [
            step(targets=["m0", "m2", "m3", "bad", "m0"]),
            step(targets=["unknown"], say="Now look at the receiving neuron."),
            step(targets=["m3", "m3"]),
            step(targets=["Receiving  NEURON"]),
        ],
        reorder=reorder,
    )
    assert [s.targets for s in frames] == [["m1", "m0", "m2"], ["m2"], ["m3"], ["m2"]]
    assert all(s.extend and not s.draw for s in frames)
    frames = compile_frames(
        [step(targets=["m2"]), step(targets=["unknown"])], board={**BOARD, "focus": "unknown"}
    )
    assert [s.targets for s in frames] == [["m2"], ["m2"]]


@pytest.mark.parametrize(
    "part,unrelated,related",
    [("cat", "education", "this CAT"), ("कल", "कला", "कल का दिन")],
)
def test_automatic_highlight_requires_whole_label_including_combining_marks(
    part, unrelated, related
):
    board = {
        **BOARD,
        "focus": "",
        "marks": [*BOARD["marks"], dict(BOARD["marks"][1], id="m4", text=part)],
    }
    frames = compile_frames(
        [step(targets=["m0"]), step(say=unrelated), step(say=related)], board=board
    )
    assert [s.targets for s in frames] == [["m0"], ["m0"], ["m4"]]


def test_new_detail_preserves_world_geometry_without_repeating_text():
    curve = mark("curve", -600, -500, 0, 0, 3000, 4096, color="violet")
    frames = compile_frames(
        [
            step(
                mark("text", 60, 50, text="Receiving neuron"),
                curve,
                curve,
                mark("text", 3000, 4210, text="New detail", color="gray"),
            )
        ]
    )
    assert frames[0].targets == ["m1", "m2"]
    assert frames[0].draw == [
        ["curve", "violet", -600, -500, 0, 0, 3000, 4096],
        ["text", 3000, 4210, "New detail", "gray"],
    ]


@pytest.mark.parametrize(("board", "extend"), [(None, True), (BOARD, False)])
def test_new_topic_no_old_targets_and_exact_tuple_conventions(board, extend):
    frames = compile_frames(
        [
            step(
                mark("oval", 20, 50, 100, 90),
                mark("box", -150, 40, 30, 25),
                mark("line", -8000, -2000, 8000, 500),
                mark("arrow", 20, 10, 20, -40),
                mark("shape", 10, 20, 50, 10, 0, 0),
                mark("contour", 1, 1, 1, 1, 4, 5, 5, 4, 1, 1, 9),
                mark("line", 10, 1, 8001, 10),
                mark("box", 10, -1, 20, -20),
                mark("script", 0, 5, 2, 3),
                targets=["m0"],
            ),
            step(mark("text", 50, 10, text="Synaptic cleft")),
        ],
        board=board,
        extend=extend,
    )
    assert all(not s.extend and not s.targets for s in frames)
    assert frames[0].draw == [
        ["oval", 20, 50, 100, 90, "blue"],
        ["box", -150, 40, 30, 25, "blue"],
        ["line", "blue", -8000, -2000, 8000, 500],
        ["arrow", "blue", 20, 10, 20, -40],
        ["shape", "blue", 10, 20, 50, 10, 0, 0],
        ["contour", "blue", 1, 1, 4, 5, 5, 4],
    ]
    assert frames[1].draw == [["text", 50, 10, "Synaptic cleft", "blue"]]


def test_compound_arrow_keeps_the_turn_and_shape_captions_survive_once():
    frames = compile_frames(
        [
            step(
                mark("box", 80, 90, 120, 160, text="A"),
                mark("oval", 550, 90, 14, 24, text="B"),
                mark("text", 550, 50, text="B"),
                mark("arrow", 140, 170, 290, 110, 550, 90),
            )
        ],
        board=None,
    )
    assert frames[0].draw == [
        ["box", 80, 90, 120, 160, "blue"],
        ["text", 140, 170, "A", "ink"],
        ["oval", 550, 90, 14, 24, "blue"],
        ["text", 550, 50, "B", "blue"],
        ["arrow", "blue", 140, 170, 290, 110, 550, 90],
    ]


def test_projected_guides_stay_distinct_from_real_arrows():
    frames = compile_frames([step(mark("dashed", 440, 260, 240, 380))], board=None)
    assert frames[0].draw == [["dashed", "blue", 440, 260, 240, 380]]

    def system(question, **cue):
        turn = Turn(request={**ASK, "question": question}, cue={"language": "en-IN", **cue})
        return request_body(turn)["messages"][0]["content"]

    hint = "Worked geometry for a path"
    assert hint in system("Which way does that ray bend?")
    assert hint not in system("Which way does that ray bend?", hasNotes=True)
    assert hint not in system("How do nerve cells communicate?")


def test_named_what_if_uses_the_current_drawing_without_requiring_a_pronoun():
    cue = {"language": "en-IN", "heading": "Straight Pencil Looks Bent", "phrase": "Predict what"}

    def system(question):
        turn = Turn(request={**ASK, "question": question}, cue=cue)
        return request_body(turn)["messages"][0]["content"]

    before_after = system("What if I pour the water out? Draw the pencil before and after.")
    assert "from the submerged object TO the observer" in before_after
    assert "one view per state" in before_after
    assert "same endpoints with a single straight ray" in before_after
    assert "submerged object" not in system("What if the Earth stopped spinning?")


def test_stream_never_confirms_unfinished_or_empty_output():
    for data in (
        '{"extend":false,"title":"a","steps":[',
        json.dumps(dict(extend=False, title="a", steps=[step()])),
    ):
        parser = CanvasSteps("Why?", None)
        assert not list(parser.feed(data))
        with pytest.raises(ValueError):
            list(parser.finish())


@pytest.mark.parametrize(
    "overrides",
    [
        dict(board=BOARD, canvas=False),
        dict(intent="teach_back"),
        dict(board={**BOARD, "elements": []}),
        dict(board={**BOARD, "marks": [BOARD["marks"][0]] * 2}),
        dict(board={**BOARD, "marks": [dict(BOARD["marks"][0], w=-1)]}),
        dict(board={**BOARD, "marks": [dict(BOARD["marks"][0], id=f"m{i}") for i in range(91)]}),
        dict(style="arbitrary"),
    ],
)
def test_board_only_accepts_bounded_mark_inventory_for_ask(overrides):
    with pytest.raises(ValidationError):
        Question.model_validate({**ASK, **overrides})


def test_tap_beats_older_dialogue_even_for_a_one_word_voice_question():
    selected = {"id": "b", "label": "Pixel patch", "atMs": 600}
    cue = {
        "language": "en-IN",
        "atMs": 2100,
        "heading": "Pixels become clues",
        "history": ["A photo has tiny squares."],
        "phrase": "Each square",
        "selected": selected,
        "regions": [selected, {"id": "a", "atMs": 1200, "label": "Network"}],
    }
    prior = {"question": "Why?", "answer": "We start by looking at the photo."}
    req = {**ASK, "question": "Explain", "region": "b", "spoken": True, "previous": [prior]}
    messages = request_body(Turn(request=req, cue=cue))["messages"]
    assert json.loads(messages[1]["content"]) == {
        "paused_lesson": {**cue, "latestRegionIds": ["a"]}
    }
    assert "paused_lesson.selected" in messages[-1]["content"]
    assert "Pixel patch" in messages[-1]["content"]
    assert "Pixel patch" not in messages[0]["content"]


@pytest.mark.parametrize("board", [None, BOARD])
def test_brevity_request_applies_to_the_whole_drawing_without_truncating_audio(board):
    question = "Show me one detail in two short sentences."
    cue = {"language": "en-IN", "atMs": 2100, "phrase": "Light enters the water."}
    req = {**ASK, "question": question, "board": board, "spoken": True}
    messages = request_body(Turn(request=req, cue=cue))["messages"]
    assert question in messages[-1]["content"]
    assert "brevity across the WHOLE answer" in messages[0]["content"]
    assert "one brief sentence each" in messages[0]["content"]


def test_fresh_frame_after_seeking_grounds_short_questions_in_current_spoken_phrase():
    cue = {"language": "en-IN", "atMs": 2100, "phrase": "Water rises in a tall tree"}
    prior = {"question": "Why?", "answer": "Light hits the boundary along the normal."}
    req = {**ASK, "question": "Why?", "previous": [prior]}
    messages = request_body(Turn(request=req, cue=cue))["messages"]
    system = messages[0]["content"]
    assert "Root pressure" in system
    assert "At normal incidence" not in system
    assert "one reason deeper" not in messages[-1]["content"]
    assert messages[-2]["content"] == prior["answer"]


def test_followup_uses_interrupted_board_and_does_not_import_unrelated_lesson_guidance():
    prior = {"question": "What is the gap?", "answer": "A signal arrives. [interrupted]"}
    cue = {"language": "en-IN", "atMs": 2100, "title": "Water rises in a tall tree"}
    req = {**ASK, "board": BOARD, "question": "Why?", "previous": [prior]}
    messages = request_body(Turn(request=req, cue=cue))["messages"]
    system = messages[0]["content"]
    assert "Root pressure" not in system
    assert "[interrupted]" in system
    assert json.loads(messages[1]["content"]) == {"paused_lesson": cue, "board": BOARD}
    assert messages[-2]["content"] == prior["answer"]
    assert "board.focus" in messages[-1]["content"]
    assert "one reason deeper" in messages[-1]["content"]


def test_schema_uses_lesson_language_and_keeps_pause_board_and_pdf_evidence_distinct():
    cue = {
        "language": "hi-IN",
        "atMs": 2100,
        "regions": [{"id": "z", "atMs": 1800, "label": "किरण"}],
        "hasNotes": True,
        "notes": [{"page": 7, "quote": "Visible evidence."}],
    }
    first = request_body(Turn(request=ASK, cue=cue))
    first_system = first["messages"][0]["content"]
    assert "extend=false" in first_system and "family-friendly" in first_system
    assert "board" not in json.loads(first["messages"][1]["content"])
    prior = {"question": "Why?", "answer": "A pulse arrives."}
    follow = request_body(
        Turn(request={**ASK, "board": BOARD, "style": "focused", "previous": [prior]}, cue=cue)
    )
    system, evidence, _, previous, prompt = follow["messages"]
    assert "extend=true" in system["content"] and "focused" in system["content"]
    assert "first encounter" in system["content"] and "Hindi" in system["content"]
    assert "Synaptic cleft" not in system["content"] and "mid-sentence" in system["content"]
    assert previous["content"] == prior["answer"]
    assert json.loads(evidence["content"]) == {
        "paused_lesson": {**cue, "latestRegionIds": ["z"]},
        "board": BOARD,
    }
    assert "Available pages are 7" in prompt["content"]
    schema = follow["response_format"]["json_schema"]["schema"]
    assert "$ref" not in json.dumps(schema)
    assert list(schema["properties"]) == ["extend", "title", "steps"]
    props = schema["properties"]["steps"]["items"]["properties"]
    assert list(props) == ["heading", "say", "targets", "draw"]
    assert props["draw"]["items"]["required"] == ["kind", "color", "points", "text"]


def test_junction_closeup_does_not_override_a_different_topic_or_the_existing_ink():
    def system(question, **fields):
        request = {**ASK, "question": question, **fields}
        return request_body(Turn(request=request, cue={"language": "en-IN"}))["messages"][0][
            "content"
        ]

    topic = "How do neurons communicate?"
    assert "facing edges ARE the membranes" in system(topic)
    assert "facing edges ARE the membranes" not in system(topic, board=BOARD)
    assert "facing edges ARE the membranes" not in system("How does a neural network learn?")


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_spoken_turn_through_gateway_and_worker(monkeypatch):
    calls, spoken = [], []
    # The previous 320-character slice cut the final word of a real lesson.
    # The streamed transcript and speech synthesis must receive the same full text.
    complete = "पानी की सतह पर किरण मुड़ती है। " * 10 + "अब तीर सीधा आँख तक जाता है।"
    assert len(complete) > 320

    class Control:
        def call(self, op, **args):
            calls.append((op, args))
            if op == "context":
                return {"language": "hi-IN", "phrase": "From the lesson"}
            if op == "admitTutor":
                return "permit"

    class Voice:
        def __init__(self, key, language, voice):
            assert key == "test"
            assert language == "hi-IN"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def say(self, text):
            spoken.append(text)
            yield b"test"

    monkeypatch.setattr(live_voice, "Voice", Voice)

    async def provider(request):
        assert str(request.url) == CEREBRAS_ENDPOINT
        assert request.headers["authorization"] == "Bearer private-ink"
        assert "api-subscription-key" not in request.headers
        wire = json.loads(request.content)
        assert wire["model"] == "inkling-2-small" and wire["reasoning_effort"] == "high"
        assert json.loads(wire["messages"][1]["content"])["board"] == BOARD
        plan = dict(
            extend=True,
            title="चित्र",
            steps=[
                step(say="यहाँ देखिए।", targets=["m3"]),
                step(mark("arrow", -4, 5, 2, 9), say=complete, targets=["m2"]),
            ],
        )
        data = json.dumps(plan)
        rows = [
            {"choices": [{"delta": {"content": data[i : i + 7]}}]} for i in range(0, len(data), 7)
        ]
        rows.append(dict(choices=[dict(delta=None, finish_reason="stop")]))
        rows.append(dict(choices=[], usage=dict(prompt_tokens=25, completion_tokens=100)))
        return httpx.Response(
            200,
            text="data: \n\n"
            + "".join("data: " + json.dumps(row) + "\n\n" for row in rows)
            + "data: [DONE]\n\n",
        )

    env = dict(CHALK_ENABLE_LIVE="1", CHALK_LIVE_SECRET="s" * 48)
    app = FastAPI()
    service = worker(
        env["CHALK_LIVE_SECRET"],
        "test",
        cerebras_key="private-ink",
        transport=httpx.MockTransport(provider),
    )
    install_live(app, Control(), env, lambda: "me", transport=httpx.ASGITransport(app=service))
    async with (
        service.router.lifespan_context(service),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        response = await client.post(
            "/v1/jobs/abc/tutor",
            json={**ASK, "board": BOARD, "spoken": True},
            headers={"X-Chalk-Request": "studio-v1", "Idempotency-Key": "attempt1"},
        )
    events = list(map(json.loads, response.text.splitlines()))
    assert [e["type"] for e in events] == ["step", "audio", "step", "audio", "done"]
    assert spoken == [e["step"]["say"] for e in events if e["type"] == "step"]
    assert spoken[-1] == complete
    assert events[0]["step"]["targets"] == ["m1", "m3"]
    assert events[0]["step"]["extend"] and events[0]["step"]["title"] == "चित्र"
    assert events[2]["step"]["draw"] == [["arrow", "blue", -4, 5, 2, 9]]
    assert "usage" not in events[-1]
    assert [op for op, _ in calls] == ["context", "admitTutor", "finishTutor"]
    assert calls[-1][1]["outputTokens"] == 100
