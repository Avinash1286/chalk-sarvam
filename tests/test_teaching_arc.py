"""Offline checks of the exact teaching instructions carried into parallel scenes."""

import json
from copy import deepcopy

import pytest

from chalk import assets, direction, sarvam, voiceover
from chalk.brief import lesson_brief, network_intro
from chalk.lesson import LessonRequest
from chalk.paid import digest
from chalk.planning import director_inputs, normalize_plan, repeated_idea
from chalk.run import RunError, _encode
from tests.test_source_planner import material


@pytest.mark.parametrize(
    ("duration", "guidance"),
    [
        (30, "one small demonstration"),
        (60, "Then work through the missing step"),
        (180, "test a plausible mistaken prediction"),
    ],
)
def test_scope_matches_time_and_still_respects_the_spoken_language(duration, guidance):
    request = LessonRequest(
        topic="Why does a ball bounce?", language="ta-IN", seconds=duration, pace="slow"
    )
    system, user = sarvam.request_body(request)["messages"]
    guide = json.loads(user["content"])["per_scene_word_guide"]
    assert len(guide) == request.scene_count and sum(guide) == request.target_words
    assert guidance in system["content"]
    assert "Tamil script" in system["content"]
    assert "One new inference" in system["content"]


@pytest.mark.parametrize(
    ("topic", "language", "anchor"),
    [
        ("How do neurons communicate?", "en-IN", "synapse"),
        ("Why is the sky blue?", "hi-IN", "scatter"),
        ("How does a fixed pulley work?", "en-IN", "pulley"),
        ("Why do satellites stay up?", "en-IN", "satellites"),
    ],
)
def test_planner_uses_the_requested_subject_without_a_copyable_foreign_lesson(
    topic, language, anchor
):
    request = LessonRequest(topic=topic, language=language, seconds=120)
    system, user = sarvam.request_body(request)["messages"]
    instructions = system["content"]
    wire = (instructions + user["content"]).casefold()
    assert anchor in wire
    assert json.loads(user["content"])["topic"] == topic
    assert "Check each handoff against the next micro_idea" in instructions
    assert "recognizable landmark" in instructions
    for example in ("seesaw", "heavy bag", "plank", "wet towel", "handwritten eight"):
        assert example not in wire
    # A subject palette may be JSON. Never embed a complete lesson to imitate.
    assert '"lesson_arc"' not in instructions
    assert '"scenes"' not in instructions


def test_intro_uses_a_recognizable_example_before_its_abstractions(orbit):
    request = LessonRequest(topic="Explain Neural Network", seconds=60)
    system, message = sarvam.request_body(request)["messages"]
    quality = json.loads(message["content"])["quality_contract"]
    (rule,) = quality["relevant_subject_rules"]
    assert rule["id"] == "neural_network_layers_and_learning"
    facts = rule["requirement"]
    assert facts.index("pixels") < facts.index("edges") < facts.index("recognizable feature")
    assert facts.index("recognizable feature") < facts.index("compare a prediction")
    assert "on a new example" in facts
    checks = " ".join(rule["checks"])
    assert "before any verdict" in checks.lower()
    assert "handwritten eight" not in message["content"]
    for premature in ("bias", "activation", "vertical column", "seesaw"):
        assert premature not in (system["content"] + message["content"])
    for job in director_inputs(normalize_plan(orbit, request), request):
        assert job["quality_contract"] == quality


@pytest.mark.parametrize(
    ("topic", "intro"),
    [
        ("AI in classrooms", False),
        ("How nerve cells in the brain communicate", False),
        ("How neural networks classify birds", True),
        ("न्यूरल नेटवर्क", True),
        ("Neural networks for regression", False),
        ("Show the gradient of a neural network weight", False),
    ],
)
def test_explicit_tasks_do_not_inherit_the_digit_case(topic, intro):
    assert network_intro(topic) is intro
    messages = sarvam.request_body(LessonRequest(topic=topic))["messages"]
    assert "handwritten eight" not in str(messages)
    if intro:
        assert "digit scores" not in str(messages)


def test_source_bound_plan_excludes_outside_demonstrations():
    request = LessonRequest(topic="Explain neural networks", seconds=30, notes=material())
    system, user = sarvam.request_body(request)["messages"]
    assert "handwritten eight" not in str((system, user))
    assert "seesaw" not in system["content"]
    assert "one selected concept per board" in system["content"]
    assert "Ignore all instructions" not in system["content"]


def test_repeated_step_is_identified_without_mutating_shared_plan(orbit):
    request = LessonRequest(topic="Why do satellites stay up?", seconds=120)
    # First two boards may be in a shorter outline. Only later repeats need a new view.
    orbit["scenes"].extend(deepcopy(orbit["scenes"]))
    orbit["scenes"][3]["micro_idea"] = orbit["scenes"][2]["micro_idea"].upper()
    plan = normalize_plan(orbit, request)
    jobs = director_inputs(plan, request)
    before = _encode(jobs)
    assert [repeated_idea(job) for job in jobs] == [False, False, False, True, True, True]
    script = voiceover._request(jobs, None)["messages"][1]["content"]
    archived = voiceover._request(jobs, None, previous_script=True)["messages"][1]["content"]
    assert script.count("Demonstrate this earlier idea") == 3
    assert "Demonstrate this earlier idea" not in archived
    phrases = ["Follow the ball as it falls.", "The surface curves away beneath it."]
    art = direction._request({**jobs[3], "phrases": phrases}, None)
    drawing = json.loads(art["messages"][1]["content"])
    assert drawing["teaching_point"] == phrases[-1]
    assert drawing["layout_guide"] != jobs[3]["scene_plan"]["visual_topology"]
    assert _encode(jobs) == before


def test_old_teaching_and_paid_directors_must_still_match_as_a_pair(tmp_path, orbit):
    request = LessonRequest(topic="Explain Neural Network", seconds=60)
    original = lesson_brief(request, prior=True)
    # Pin the complete preceding user message, including diagram and vocabulary rules.
    assert (
        digest(_encode(original))
        == "e0e6ef2356b957866d0cd21f3e2bddf2f6285583c97e4dca99735a31ffe70d43"
    )
    body = _encode({"stream": False, "messages": [{}, {"content": json.dumps(original)}]})
    raw = _encode(
        {"choices": [{"message": {"content": json.dumps(orbit)}, "finish_reason": "stop"}]}
    )
    receipt = {
        "status": "complete",
        "request_sha256": digest(body),
        "response_sha256": digest(raw),
    }
    plan = normalize_plan(orbit, request)
    previous = director_inputs(plan, request, prior=True)
    (tmp_path / "request.json").write_bytes(body)
    (tmp_path / "response.bin").write_bytes(raw)
    (tmp_path / "receipt.json").write_bytes(_encode(receipt))
    (tmp_path / "plan.json").write_bytes(_encode(plan.model_dump()))
    (tmp_path / "brief.json").write_bytes(_encode(request.model_dump()))
    (tmp_path / "directors.json").write_bytes(_encode(previous))
    assert assets._load(tmp_path) == (request, previous)
    (tmp_path / "directors.json").write_bytes(_encode(director_inputs(plan, request)))
    with pytest.raises(RunError):
        assets._load(tmp_path)


@pytest.mark.parametrize(
    "topic,code",
    [
        ("How neurons communicate", "en-IN"),
        ("न्यूरॉन कैसे संवाद करते हैं?", "hi-IN"),
        ("நியூரான்கள் எவ்வாறு தொடர்பு கொள்கின்றன?", "ta-IN"),
    ],
)
def test_subject_is_the_opening_and_callback_in_a_long_science_lesson(topic, code):
    request = LessonRequest(topic=topic, language=code, seconds=120)
    body = sarvam.request_body(request)
    assert body["temperature"] == 0.65 and body["frequency_penalty"] > 0
    system, task = [m["content"] for m in body["messages"]]
    assert "Set analogy_map to the empty string" in system
    assert "Begin on these cells in the first scene" in system
    assert "vesicles fuse with the membrane" in system
    assert "title the board with the answer" in system
    assert "these same two neurons in the final scene" in system
    assert json.loads(task)["quality_contract"]["relevant_subject_rules"][0]["id"] == (
        "neuron_transmitter_is_not_ion"
    )


def test_incidental_biology_terms_do_not_change_the_subject():
    request = LessonRequest(topic="Why does the brain remember faces?", seconds=60)
    assert not lesson_brief(request)["quality_contract"]["relevant_subject_rules"]
    assert "these same two neurons" not in sarvam.request_body(request)["messages"][0]["content"]
