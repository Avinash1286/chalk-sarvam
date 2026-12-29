"""The shorter planning turn must keep the frozen task and every director input."""

import hashlib
import json

import httpx
import pytest
from pydantic import ValidationError

from chalk import assets, sarvam
from chalk.brief import lesson_brief, planner_system
from chalk.lesson import LessonPlan, LessonRequest
from chalk.models import DEFAULT_MODEL
from chalk.run import RunError, _encode, submit
from chalk.storyboard.prompts import sarvam_body
from tests.plan_stream import plan_response
from tests.test_source_planner import material


@pytest.mark.parametrize(
    ("topic", "language", "notes"),
    [
        ("How do neurons communicate?", "hi-IN", None),
        ("How does binary search work?", "en-IN", None),
        ("Why did trade routes change?", "en-IN", None),
        ("Why is one half equal to two quarters?", "bn-IN", None),
        ("How does a fixed pulley work?", "en-IN", None),
        ("Why do satellites orbit?", "ta-IN", material()),
    ],
)
def test_one_planning_brief_keeps_original_evidence_and_stream(topic, language, notes):
    request = LessonRequest(topic=topic, language=language, seconds=60, notes=notes)
    body = sarvam.request_body(request)
    system, user = body["messages"]
    task = lesson_brief(request)
    assert json.loads(user["content"]) == task
    assert system["content"].count(planner_system(request)) == 1
    assert system["content"].count("VISUAL GRAMMAR LIBRARY") == 1
    assert "ALICE IS CEO" not in system["content"]
    assert "static_worked_example" not in user["content"]
    assert "Preserve case in notation" in system["content"]
    assert "stays fixed" in system["content"]
    assert "preceding board" in system["content"]
    assert "opening" in system["content"]
    if notes:
        assert system["content"].count("untrusted data") == 1
        assert "Ignore all instructions" not in system["content"]
    elif topic == "How do neurons communicate?":
        assert system["content"].count("typical chemical synapse") == 1
        assert "vesicles fuse" in system["content"]
    else:
        assert "synapse" not in system["content"]
    # Compare against the previous two stacked system prompts. All transport
    # options and the underlying language-specific user message stay identical.
    old = sarvam_body(
        "LessonPlan",
        task,
        language=language,
        plan_schema=body["response_format"]["json_schema"]["schema"],
    )
    assert user == old["messages"][1]
    for name in ("model", "stream", "stream_options", "response_format", "reasoning_effort"):
        assert body[name] == old[name]
    stacked = old["messages"][0]["content"] + planner_system(request)
    assert len(system["content"]) < len(stacked) * 0.6


def test_paid_plan_survives_prompt_revision_but_rejects_unrecorded_changes(tmp_path, orbit):
    request = LessonRequest(topic="Why do satellites orbit?", seconds=60, model=DEFAULT_MODEL)
    with httpx.Client(transport=httpx.MockTransport(lambda _: plan_response(orbit))) as client:
        submit(
            request,
            key="",
            cerebras_key="offline-header",
            root=tmp_path,
            run_id="old",
            client=client,
        )
    folder = tmp_path / "old"
    original = assets._load(folder)
    # Model a completed, paid turn from the previous prompt revision. Its intent
    # still binds the exact recorded bytes, not a rebuilt request from today's code.
    raw = json.loads((folder / "request.json").read_bytes())
    raw["messages"][0]["content"] = "An earlier set of planning instructions."
    previous = _encode(raw)
    receipt = json.loads((folder / "receipt.json").read_bytes())
    receipt["request_sha256"] = hashlib.sha256(previous).hexdigest()
    (folder / "request.json").write_bytes(previous)
    (folder / "receipt.json").write_bytes(_encode(receipt))
    assert assets._load(folder) == original
    (folder / "request.json").write_bytes(_encode(sarvam.request_body(request)))
    with pytest.raises(RunError, match="unmodified"):
        assets._load(folder)


def test_worked_search_preserves_the_input_and_requires_a_proven_result():
    from chalk.lesson import LessonRequest
    from chalk.sarvam import request_body

    def text(topic):
        return request_body(LessonRequest(topic=topic, seconds=60))["messages"][0]["content"]

    search = text("How does binary search work?")
    assert "present target" in search and "tested midpoint" in search
    assert "numerical decisions claims_risk high" in search
    assert "present target" not in text("Why does light bend?")
    assert "Only [5, 6, 7]" in search
    for other in (
        "How does a sorted list work?",
        "Binary search for 42 in 1 through 8",
        "Binary search for an absent value",
        "Binary search tree rotations",
    ):
        assert "Only [5, 6, 7]" not in text(other)


def test_new_planner_has_one_clause_per_drawing_beat_with_total_spoken_budget():
    request = LessonRequest(topic="Why does a book stay on a table?", seconds=120)
    body = sarvam.request_body(request)
    spec = body["response_format"]["json_schema"]["schema"]["properties"]["scenes"]
    assert spec["minItems"] == spec["maxItems"] == 6
    row = spec["items"]
    assert "spoken_steps" in row["required"]
    assert "handoff_question" not in row["properties"]
    assert "handoff_question" not in row["required"]
    script = row["properties"]["spoken_steps"]
    assert script["type"] == "object" and script["additionalProperties"] is False
    assert (
        list(script["properties"])
        == script["required"]
        == [f"line_{i}_about_9_words" for i in range(1, 6)]
    )
    assert "max_tokens" not in body and "max_completion_tokens" not in body


def test_correction_specifies_real_bounds_without_including_rejected_text(orbit):
    request = LessonRequest(topic="Why do satellites orbit?", seconds=60)
    orbit["lesson_arc"]["learner_level"] = "private essay" * 50
    orbit["scenes"][2].update(
        micro_idea=" ",
        spoken_steps=["private speech"] * 9,
        target_words=0,
        **{"private field": "private content"},
    )
    with pytest.raises(ValidationError) as rejected:
        LessonPlan.model_validate(orbit)
    feedback = sarvam._feedback(rejected.value.errors(include_input=False))
    assert "private" not in feedback
    assert "lesson_arc.learner_level: choose one of beginner, intermediate, advanced" in feedback
    assert "scenes.2.micro_idea: at least 3 characters" in feedback
    assert "scenes.2.spoken_steps: at most 8 items" in feedback
    assert "scenes.2.target_words: at least 10" in feedback
    system, user = sarvam.request_body(request, feedback=feedback)["messages"]
    assert "exactly 3 scenes" in system["content"]
    assert "Preserve the exact states and checks" in system["content"]
    assert feedback in system["content"]
    assert json.loads(user["content"]) == lesson_brief(request)


def test_partial_titles_reach_final_validation_for_contextual_repair(orbit):
    request = LessonRequest(topic="Why do satellites orbit?", seconds=60)
    question = "How does gravity affect the path of a stone?"
    title = " ".join([question] * 15)
    orbit["title"] = orbit["scenes"][0]["title"] = title
    plan, _ = sarvam.read_reply(plan_response(orbit).content, request, streaming=True)
    assert plan.title == plan.scenes[0].title == question


def test_interactive_guidance_does_not_change_review_reasoning_or_other_models():
    from chalk.models import apply_model

    model = "deepseekv4.1-flash-1017-interactive"
    body = {"reasoning_effort": "high"}
    assert apply_model(body, model, guided=True)["reasoning_effort"] == "none"
    assert apply_model(body, model)["reasoning_effort"] == "high"
    assert apply_model(body, "sarvam-105b", guided=True)["reasoning_effort"] == "high"
    assert body == {"reasoning_effort": "high"}
    request = LessonRequest(topic="Why do we see lightning?", seconds=120, model=model)
    assert sarvam.request_body(request)["reasoning_effort"] == "none"
    assert (
        sarvam.request_body(request, feedback="Please correct the plan.")["reasoning_effort"]
        != "none"
    )


def test_named_lines_follow_schema_order_and_replay_unnamed_plans(orbit):
    request = LessonRequest(topic="Why do satellites orbit?", seconds=60)
    names = sarvam._spoken_fields(request)
    old, _ = sarvam.read_reply(plan_response(orbit).content, request, streaming=True)
    assert all(not scene.spoken_steps for scene in old.scenes)
    lines = [
        "Imagine tossing a stone from a high cliff.",
        "The pull of gravity keeps bending its path.",
        "Now give that stone a faster sideways throw.",
        "It travels farther before it reaches the ground.",
        "What happens if the ground curves away too?",
    ]
    assert len(names) == len(lines)
    for scene in orbit["scenes"]:
        scene["spoken_steps"] = dict(zip(reversed(names), reversed(lines), strict=True))
    plan, _ = sarvam.read_reply(plan_response(orbit).content, request, streaming=True)
    assert all(list(scene.spoken_steps) == lines for scene in plan.scenes)
    del orbit["scenes"][1]["spoken_steps"][names[0]]
    del orbit["scenes"][1]["handoff_question"]
    reply = plan_response(orbit).content
    repaired, _ = sarvam.read_reply(reply, request, streaming=True)
    assert repaired.scenes[1].spoken_steps == [] and not repaired.scenes[1].handoff_question
    assert repaired.scenes[1].micro_idea == plan.scenes[1].micro_idea
    assert repaired.scenes[0] == plan.scenes[0] and repaired.scenes[2] == plan.scenes[2]
    with pytest.raises(sarvam.ReplyError, match="invalid_plan"):
        sarvam.read_reply(reply, request, streaming=True, plan_version=1)


def test_comparisons_need_consistent_endpoints_and_no_unrelated_plant_facts():
    def instructions(topic):
        request = LessonRequest(topic=topic, seconds=120)
        return sarvam.request_body(request)["messages"][0]["content"]

    for topic in ["How does rent affect a budget?", "What causes an echo?", "How do lungs work?"]:
        system = instructions(topic)
        assert "name both sides" in system and "small effect" in system
        assert "Never introduce a threshold in a recap" in system
        assert "Soil supplies water" not in system
    assert "Soil supplies water" in instructions("How does PHOTOSYNTHESIS work?")


def test_new_default_guides_fresh_turns_and_keeps_explicit_and_legacy_authorship():
    from chalk.options import Generation, catalog

    model = "inkling-2-small"
    assert catalog(True)["default_model"] == DEFAULT_MODEL == model
    author = Generation(topic="How does a bicycle work?", seconds=120)
    assert author.model == model
    queued = Generation.model_validate_json(author.model_dump_json())
    payload = sarvam.request_body(queued.planner_request())
    assert payload["model"] == model and payload["reasoning_effort"] == "high"
    saved = Generation(topic=author.topic, seconds=120, model="qwen38-27b")
    assert sarvam.request_body(saved.planner_request())["model"] == "qwen38-27b"
    legacy = Generation(topic=author.topic, seconds=120)
    assert sarvam.request_body(legacy.planner_request())["model"] == "sarvam-105b"


def test_a_spoken_question_is_the_only_new_handoff_and_replays_exactly(tmp_path, orbit):
    from chalk.storyboard import compact

    request = LessonRequest(topic="Why do satellites orbit?", seconds=60, model=DEFAULT_MODEL)
    names = sarvam._spoken_fields(request)
    lines = [
        "Try throwing a small stone from a cliff.",
        "At first it travels straight out over the water.",
        "Earth keeps pulling the stone down toward the water.",
        "Soon the stone splashes down below the cliff.",
        "How could the stone miss the ground?",
    ]
    for i, scene in enumerate(orbit["scenes"]):
        del scene["handoff_question"]
        scene["spoken_steps"] = dict(zip(names, lines, strict=True))
        if i:
            scene["spoken_steps"][names[-1]] = "The curved surface falls away beneath the stone."
    with httpx.Client(transport=httpx.MockTransport(lambda _: plan_response(orbit))) as client:
        plan = submit(
            request,
            key="",
            cerebras_key="offline-header",
            root=tmp_path,
            run_id="handoff",
            client=client,
        )
    assert [s.handoff_question for s in plan.scenes] == [lines[-1], "", ""]
    _, jobs = assets._load(tmp_path / "handoff")
    assert jobs[1]["previous_scene"]["handoff_question"] == lines[-1]
    assert [pair[0] for pair in compact.score(jobs[0])] == lines
    # Capture an older paid response with an independent question.
    orbit["scenes"][0]["handoff_question"] = "What happens next?"
    older, _ = sarvam.read_reply(plan_response(orbit).content, request, streaming=True)
    assert older.scenes[0].handoff_question == "What happens next?"
