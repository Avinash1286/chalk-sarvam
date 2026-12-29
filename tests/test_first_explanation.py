"""The narration must carry a beginner through a worked example on the lesson clock."""

from hashlib import sha256

import httpx
import pytest

from chalk.lesson import LessonRequest
from chalk.paid import exchange
from chalk.planning import director_inputs, normalize_plan
from chalk.run import RunError, _encode
from chalk.sarvam import ENDPOINT
from chalk.voiceover import _request, write_script
from tests.test_source_planner import cited, material
from tests.test_voiceover import KEY, answer


@pytest.mark.parametrize("language", ["en-IN", "hi-IN"])
def test_script_gets_the_teaching_handoffs_without_art_direction(orbit, language):
    req = LessonRequest(topic="Why do satellites orbit?", language=language, seconds=60)
    jobs = director_inputs(normalize_plan(orbit, req), req)
    system, message = (m["content"] for m in _request(jobs, None)["messages"])
    assert "no prior knowledge" in system
    assert "ONE new visible idea" in system
    assert "both endpoints before" in system
    for key in ("learner_level", "core_misconception", "running_example", "analogy_map"):
        assert orbit["lesson_arc"][key] in message
    offsets = []
    for scene in orbit["scenes"]:
        offsets.append(message.index(scene["micro_idea"]))
        assert "First visible anchor:" not in message
        assert "Lead into:" not in message
        assert scene["visual_topology"] not in message
    assert offsets == sorted(offsets)


def test_network_starts_with_a_task_and_keeps_explicit_technical_requests(orbit):
    def prompt(topic):
        req = LessonRequest(topic=topic, seconds=60)
        return _request(director_inputs(normalize_plan(orbit, req), req), None)["messages"][1][
            "content"
        ]

    intro = prompt("Explain neural networks")
    assert "learn patterns from examples" in intro
    assert "fresh prediction" in intro
    assert "bias and an activation" not in intro and "A loop score" not in intro
    technical = prompt("Explain bias and activation in a neural network")
    assert "bias and an activation" in technical
    assert "Skip unrelated equations" not in technical


def test_notes_use_only_supported_explanations(orbit):
    req = LessonRequest(topic="Explain neural networks", seconds=60, notes=material())
    jobs = director_inputs(normalize_plan(cited(orbit), req), req)
    system, message = (m["content"] for m in _request(jobs, None)["messages"])
    assert "Never supply a missing cause" in system
    assert "Gravity pulls down." in message
    assert orbit["lesson_arc"]["running_example"] not in message
    assert "handwritten" not in message and "towel" not in system


@pytest.mark.parametrize(
    ("topic", "original_hash"),
    [
        (
            "Explain Neural Network",
            "d82519f230892c850cee5c8dc1e65a657b19006cc8d18b73463070c073e4cef0",
        ),
        ("Study notes", "c3a59cf57f46a001ede7726bc22681234abd0c48a6cac15fec2c0a06546e3efb"),
    ],
)
def test_previous_scripts_match_the_original_receipt_and_reuse_correction(
    orbit, topic, original_hash, tmp_path
):
    notes = material() if topic == "Study notes" else None
    req = LessonRequest(topic=topic, seconds=60, notes=notes)
    plan = normalize_plan(cited(orbit) if notes else orbit, req)
    jobs = director_inputs(plan, req, prior=not notes)
    # Digests of synthetic fixture requests captured before the new teaching prompts.
    original = _request(jobs, None, previous_script=True)
    assert sha256(_encode(original)).hexdigest() == original_hash
    assert _request(jobs, None) != original
    correction = _request(
        jobs,
        "Every scene needs complete, spoken phrases without placeholders.",
        previous_script=True,
    )
    draft = {f"s0{i}": [f"Where does clue {i} start?", "Trace the same stone."] for i in (1, 2, 3)}
    replies = iter(({}, draft))
    with httpx.Client(transport=httpx.MockTransport(lambda _: answer(next(replies)))) as client:
        for folder, body in (("script", original), ("script-correction", correction)):
            exchange(tmp_path / folder, client=client, key=KEY, url=ENDPOINT, body=body)

    def offline(_):
        pytest.fail("A saved voiceover must never trigger another submission")

    with httpx.Client(transport=httpx.MockTransport(offline)) as client:
        assert write_script(client=client, key=KEY, jobs=jobs, directory=tmp_path) == draft
        jobs[0]["topic"] = "An unrelated question"
        with pytest.raises(RunError, match="changed or corrupt"):
            write_script(client=client, key=KEY, jobs=jobs, directory=tmp_path)
