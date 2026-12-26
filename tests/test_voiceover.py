import json

import httpx
import pytest

from chalk.brief import neuron_pair, visual_key, wrong_synapse_path
from chalk.direction import direct
from chalk.lesson import LessonPlan, LessonRequest
from chalk.planning import director_inputs
from chalk.run import RunError
from chalk.voiceover import _without_echo, write_script

KEY = "test-only-speech-header"


def answer(value):
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": json.dumps(value)}, "finish_reason": "stop"}]},
    )


@pytest.fixture
def jobs(orbit):
    req = LessonRequest(topic="How neurons communicate", seconds=60)
    return director_inputs(
        LessonPlan.model_validate(
            {**orbit, "scenes": [{**s, "story_role": "hook"} for s in orbit["scenes"]]}
        ),
        req,
    )


def test_voiceover_uses_whole_lesson_and_never_speaks_control_fields(tmp_path, jobs):
    calls = []
    ids = ["s01", "s02", "s03"]
    valid = {
        i: ["An electrical impulse reaches the sending terminal.", "How can it cross the gap?"] * 3
        for i in ids
    }

    def serve(request):
        body = json.loads(request.content)
        calls.append(body)
        assert "max_tokens" not in body
        assert body["response_format"]["json_schema"]["schema"]["required"] == ids
        if len(calls) == 1:
            return answer({i: ["A sentence.", "spoken_words", "44", "phrases", "5"] for i in ids})
        return answer(valid)

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        for _ in range(2):
            assert write_script(client=client, key=KEY, jobs=jobs, directory=tmp_path) == valid
    assert len(calls) == 2


def test_bad_repair_does_not_replace_speakable_script(tmp_path, jobs):
    valid = {f"s0{i}": ["This is a sentence.", "And here is another."] for i in range(1, 4)}
    responses = iter([valid, {"s01": ["spoken_words", "44"]}])
    with httpx.Client(transport=httpx.MockTransport(lambda _: answer(next(responses)))) as client:
        assert write_script(client=client, key=KEY, jobs=jobs, directory=tmp_path) == valid


def test_unusable_script_never_reaches_tts(tmp_path, jobs):
    with httpx.Client(transport=httpx.MockTransport(lambda _: answer({}))) as client:
        with pytest.raises(RunError, match="No media"):
            write_script(client=client, key=KEY, jobs=jobs, directory=tmp_path)
    assert not (tmp_path / "lesson-script.json").exists()


def test_closing_echo_avoids_voice_repetition_but_preserves_new_information():
    sentence = "The cell combines many different signals before a new spike can begin."
    first = [sentence, "Some of them counteract others."]
    assert _without_echo([*first, sentence]) == first
    changed = sentence.replace("can begin", "cannot begin")
    assert _without_echo([*first, changed]) == [*first, changed]


@pytest.mark.parametrize(
    "text",
    [
        "Calcium entry into the vesicles causes release.",
        "These chemicals drift across the gap into the soma.",
        "Its contents merge with the membrane.",
    ],
)
def test_compartment_mixups_are_rejected(text):
    assert wrong_synapse_path(text)
    assert not wrong_synapse_path(
        "Calcium enters the terminal. The vesicles fuse with its membrane."
    )


def test_lesson_plan_mixing_up_compartments_does_not_propagate(tmp_path, jobs):
    jobs[0]["scene_plan"]["micro_idea"] = "Calcium enters the vesicles."

    def serve(request):
        message = json.loads(request.content)["messages"][1]["content"]
        assert "Calcium enters the vesicles." not in message
        return answer(
            {f"s0{i}": ["Calcium enters the vesicles.", "This is a mistake."] for i in range(1, 4)}
        )

    with (
        httpx.Client(transport=httpx.MockTransport(serve)) as client,
        pytest.raises(RunError, match="No media"),
    ):
        write_script(client=client, key=KEY, jobs=jobs, directory=tmp_path)


def test_neuron_palette_does_not_leak_to_unrelated_subjects():
    assert neuron_pair("How neurons communicate")
    for topic in (
        "How do artificial neural networks communicate?",
        "A motor neuron's muscle",
        "Brain anatomy",
        "How data travels",
    ):
        assert not visual_key(topic)


def test_direction_keeps_approved_phrases_and_drops_repeated_captions(tmp_path, jobs):
    job = {**jobs[0], "phrases": ["A message reaches the axon.", "It travels along the axon."]}
    labels = [
        {"text": "Axon", "position": "above"},
        {"text": "A message reaches the axon", "position": "below"},
    ]
    feature = {"drawing": "A slender blue axon.", "position": "center", "labels": labels}
    scene = {
        "teaching_point": "Follow the signal.",
        "composition": "Horizontal axon.",
        "beats": {"ink_2": feature, "ink_1": feature},
    }
    broken = {**scene, "composition": "JSON_PLACEHOLDER_3"}
    responses = iter([broken, scene])
    with httpx.Client(transport=httpx.MockTransport(lambda _: answer(next(responses)))) as client:
        director, prompt = direct(client=client, key=KEY, job=job, directory=tmp_path)
    assert director["script"] == " ".join(job["phrases"])
    board = json.loads(prompt)
    assert board["allowed_text"] == [job["scene_plan"]["title"], "Axon"]
    assert board["palette_for_visible_features_only"]["sending cell"] == "pale blue"
    assert "calcium ions" not in board["palette_for_visible_features_only"]
    assert board["features"][1]["labels"] == []
