import json

import httpx
import pytest

from chalk.brief import neuron_pair, visual_key, wrong_synapse_path
from chalk.direction import direct
from chalk.languages import LANGUAGES
from chalk.lesson import LessonPlan, LessonRequest
from chalk.paid import exchange
from chalk.planning import director_inputs
from chalk.pronunciation import spoken_notation
from chalk.run import RunError
from chalk.sarvam import ENDPOINT
from chalk.voiceover import _request, _without_echo, write_script

KEY = "test-only-speech-header"


def answer(value, reason="stop"):
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": json.dumps(value)}, "finish_reason": reason}]},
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
        i: ["An impulse reaches the sending neuron’s terminal.", "How can it cross the gap?"] * 3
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
    valid = {
        f"s0{i}": ["One neuron sends a signal.", "A second neuron receives it."]
        for i in range(1, 4)
    }
    responses = iter([valid, {"s01": ["spoken_words", "44"]}])
    with httpx.Client(transport=httpx.MockTransport(lambda _: answer(next(responses)))) as client:
        assert write_script(client=client, key=KEY, jobs=jobs, directory=tmp_path) == valid


@pytest.fixture
def short_draft(jobs):
    # 34 words per 40-word scene, at the lower end of the natural voice pace.
    phrases = [
        "A stone keeps falling as it travels sideways above the ground.",
        "Earth curves away beneath the stone while it falls toward Earth.",
        "What if that curve perfectly matches how far the stone has fallen?",
    ]
    return {job["scene_plan"]["id"]: phrases for job in jobs}


@pytest.mark.parametrize("echo", [False, True])
@pytest.mark.parametrize("reason", ["stop", "length"])
def test_speakable_draft_uses_one_request_even_on_resume(tmp_path, jobs, short_draft, echo, reason):
    arc = jobs[0]["lesson_plan"]["lesson_arc"]
    expected = short_draft
    if echo:
        expected = {scene: [*lines, "That's an orbit."] for scene, lines in short_draft.items()}
    calls = []

    def serve(request):
        calls.append(request)
        prompt = json.loads(request.content)["messages"][1]["content"]
        assert arc["running_example"] in prompt and arc["aha_sentence"] in prompt
        assert "4 phrases averaging 10 words" in prompt
        if echo:
            return answer({scene: [*lines, lines[0]] for scene, lines in expected.items()}, reason)
        return answer(expected, reason)

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        for _ in range(2):
            assert write_script(client=client, key=KEY, jobs=jobs, directory=tmp_path) == expected
    assert len(calls) == 1
    assert not (tmp_path / "script-correction").exists()


def test_pre_upgrade_voiceover_keeps_its_selected_correction(tmp_path, jobs, short_draft):
    corrected = {
        scene: [*lines, "Now the stone stays in orbit."] for scene, lines in short_draft.items()
    }
    repair = (
        "The previous draft had 102 words. Rewrite for 120 spoken words. "
        "Use concise, concrete language. Explain the topic directly, without an analogy."
    )
    responses = iter([short_draft, corrected])
    with httpx.Client(transport=httpx.MockTransport(lambda _: answer(next(responses)))) as client:
        for folder, note in (("script", None), ("script-correction", repair)):
            exchange(
                tmp_path / folder,
                client=client,
                key=KEY,
                url=ENDPOINT,
                body=_request(jobs, note, legacy=True),
            )
        assert write_script(client=client, key=KEY, jobs=jobs, directory=tmp_path) == corrected


@pytest.mark.parametrize("language", LANGUAGES)
def test_unambiguous_scientific_signs_and_powers_are_spoken_once(language):
    signed = spoken_notation("−5°C", language)
    assert signed != "5°C" and "−" not in signed
    assert signed == spoken_notation("-5°C", language)
    assert signed == spoken_notation(signed, language)
    assert spoken_notation("−5°C to −5°C", language) == f"{signed} to {signed}"
    squared = spoken_notation("r²", language)
    assert squared == spoken_notation("r^2", language)
    assert squared.startswith("r ") and squared != spoken_notation("r³", language)
    unchanged = "5–12°C, 5-12°C, Ca²⁺, 2026-12-28, SARS-CoV-2."
    assert spoken_notation(unchanged, language) == unchanged


def test_circle_and_scientific_notation():
    script = "πr² is 19.63 cm². The volume is 1 m³. Use 10⁻³ and 8−3."
    assert spoken_notation(script, "en-IN") == (
        "pi r squared is 19.63 square centimeters. The volume is 1 cubic meter. "
        "Use 10 to the power of minus 3 and 8 minus 3."
    )
    assert (
        spoken_notation("1 mL equals 1000 μL.", "en-IN") == "1 milliliter equals 1000 microliters."
    )
    assert spoken_notation("9.8 m/s²", "en-IN") == "9.8 meters per second squared"


@pytest.mark.parametrize("old", [False, True])
def test_canonical_spoken_draft_replays_without_changing_older_receipts(
    tmp_path, jobs, short_draft, old
):
    draft = {scene: [*lines, "The temperature is −5°C."] for scene, lines in short_draft.items()}
    calls = []

    def serve(request):
        calls.append(request)
        return answer(draft)

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        if old:
            exchange(
                tmp_path / "script",
                client=client,
                key=KEY,
                url=ENDPOINT,
                body=_request(jobs, None, verbalize=False),
            )
        for _ in range(2):
            script = write_script(client=client, key=KEY, jobs=jobs, directory=tmp_path)
            assert script["s01"][-1] == (
                "The temperature is −5°C." if old else "The temperature is minus 5°C."
            )
    assert len(calls) == 1


def test_missing_script_record_cannot_trigger_new_paid_request(tmp_path, jobs):
    (tmp_path / "lesson-script.json").write_text("{}")
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: pytest.fail("resubmitted"))
    ) as client:
        with pytest.raises(RunError, match="receipt missing"):
            write_script(client=client, key=KEY, jobs=jobs, directory=tmp_path)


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
