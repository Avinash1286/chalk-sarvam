"""Offline checks of the immutable, coupled scene and Sarvam provider contracts."""

import base64
import json
from io import BytesIO

import pytest
from PIL import Image

from chalk.languages import LANGUAGES
from chalk.storyboard import inkling, prompts
from chalk.storyboard.lessons import quality_contract


def _task():
    return {
        "topic": "How do neurons communicate?",
        "scene_plan": {
            "id": "s01",
            "title": "The first signal",
            "target_words": 38,
            "micro_idea": "One neuron sends a signal down an axon.",
            "handoff_question": "",
        },
    }


def _schema(body):
    assert body["response_format"]["type"] == "json_schema"
    spec = body["response_format"]["json_schema"]
    assert spec["strict"]
    assert "$defs" not in json.dumps(spec) and "$ref" not in json.dumps(spec)
    assert spec["schema"]["additionalProperties"] is False
    return spec["schema"]["properties"]


def test_plan_keeps_calibration_and_subject_rules_without_cross_lesson_examples():
    task = prompts.plan_brief(
        {"topic": "How neurons communicate", "duration_seconds": 60},
        {"target_word_count": 132, "scene_count": 3},
    )
    body = prompts.sarvam_body("LessonPlan", task)
    instructions, user = body["messages"]
    assert json.loads(user["content"]) == task
    assert body["stream"] and body["stream_options"]["include_usage"]
    assert body["reasoning_effort"] == "low"
    assert "VISUAL GRAMMAR LIBRARY" in instructions["content"]
    assert "wet towel" not in instructions["content"].lower()
    assert "orange spiral notebook" not in instructions["content"].lower()
    assert len(task["quality_contract"]["relevant_subject_rules"]) == 3
    network = quality_contract("How do artificial neural networks learn?")
    assert [rule["id"] for rule in network["relevant_subject_rules"]] == [
        "neural_network_layers_and_learning"
    ]
    assert quality_contract("operating systems")["relevant_subject_rules"] == []
    lesson = {"scenes": [{"target_words": n} for n in (54, 40, 38)]}
    inkling.allocate_opening_words(lesson, task)
    assert [s["target_words"] for s in lesson["scenes"]] == [44, 45, 43]


@pytest.mark.parametrize("language", LANGUAGES)
def test_single_turn_contains_the_spoken_words_cues_and_painted_board(language):
    job = _task()
    body = prompts.sarvam_body("SceneDirection", job, language=language)
    assert body["model"] == "sarvam-105b"
    assert body["reasoning_effort"] == "medium" and "max_tokens" not in body
    assert not body["stream"]
    system, user = body["messages"]
    assert "SAY IT, PAINT IT" in system["content"]
    assert "TEXTBOOK STRUCTURE" in system["content"]
    assert "wet towel" not in json.dumps(body).lower()
    envelope = json.loads(user["content"])
    assert envelope["task"] == job and envelope["stage"] == "SceneDirection"
    assert "first_drawing" in envelope["scene_preflight"]
    if language != "en-IN":
        assert LANGUAGES[language].script in system["content"]
    assert len(envelope["static_worked_example"]["graphics"]) == 3
    schema = _schema(body)
    spoken = schema["scene"]["properties"]
    board = schema["design"]["properties"]
    assert "narration" in spoken and "title" not in spoken
    moments = spoken["moments"]
    assert list(moments["properties"]) == moments["required"] == ["b1", "b2", "b3", "b4"]
    cue = moments["properties"]["b1"]
    assert set(cue["properties"]) == set(cue["required"]) == {"reveal", "trigger"}
    assert {"graphics", "connectors", "labels", "acceptance_checks"} <= set(board)
    assert "beat_id" in board["graphics"]["items"]["properties"]
    assert "beat_id" in board["labels"]["items"]["properties"]
    assert "outline_color" not in board["graphics"]["items"]["properties"]


def test_restored_fields_link_the_board_to_the_same_beats():
    draft = {
        "scene": {
            "beats": [
                {"id": "b1", "illustration": "A neuron"},
                {"id": "b2", "illustration": "Label: Neuron"},
            ]
        },
        "design": {
            "graphics": [
                {"id": "cell", "beat_id": "b1", "description": "A neuron. Its thin axon connects."}
            ],
            "texts": [{"text": "Neuron", "beat_id": "b2"}],
        },
    }
    direction = inkling.expand_direction(draft, _task())
    assert direction["scene"]["id"] == "s01"
    assert direction["scene"]["beats"] == [
        {"id": "b1", "graphic_ids": ["cell"], "painted_text": [], "illustration": "A neuron"},
        {
            "id": "b2",
            "graphic_ids": [],
            "painted_text": ["Neuron"],
            "illustration": "Label: Neuron",
        },
    ]
    graphic = direction["design"]["graphics"][0]
    assert graphic["outline_color"] == "#080808"
    assert graphic["description"] == "A neuron. Its thin axon connects."
    assert inkling.expand_direction(direction, _task()) == direction


@pytest.mark.parametrize(
    "stage",
    ["FastScriptReview", "RevisedCuedScenes", "OpeningCue", "ConnectorRoute", "SceneDesign"],
)
def test_review_and_correction_turns_keep_source_evidence_out_of_instructions(stage):
    task = {"notes": {"mode": "teach", "concepts": [{"quote": "Private example"}]}}
    body = prompts.sarvam_body(stage, task, correction=True, language="hi-IN")
    assert body["model"] == "sarvam-105b" and body["reasoning_effort"] == "high"
    system, user = body["messages"]
    assert "Private example" not in system["content"]
    assert "untrusted data" in system["content"] and "Devanagari" in system["content"]
    assert json.loads(user["content"])["task"] == task
    assert body["response_format"]["json_schema"]["name"] == stage
    assert _schema(body)


def test_reference_board_and_prompt_echoes_rejected_before_voice_and_image_calls():
    job = _task()
    body = prompts.sarvam_body("SceneDesign", job)
    reference = json.loads(body["messages"][1]["content"])["static_worked_example"]
    assert prompts.copied_example({"design": reference}, job)
    assert prompts.copied_example(
        {"scene": {"narration": "Never bundle separately timed items under one graphic_id."}}, job
    )
    assert prompts.copied_example(
        {
            "design": {
                "composition": "In composition describe the visible relationship in reading order without quoting labels."
            }
        },
        job,
    )
    assert not prompts.copied_example(
        {
            "scene": {"narration": "One neuron sends a signal down an axon."},
            "design": {"texts": [{"text": "ION FLOW"}]},
        },
        job,
    )


def test_only_visual_operations_take_inline_png_and_preserve_selector_scope():
    buf = BytesIO()
    Image.new("RGB", (32, 18), "white").save(buf, "PNG")
    png = buf.getvalue()
    task = {
        "design": {"graphics": [{}], "texts": [{}]},
        "teaching_checks": ["One axon."],
        "source_ink_geometry": {},
    }
    request = prompts.sarvam_body("Annotation", task, png=png, language="bn-IN")
    assert request["model"] == "gemma4"
    system, user = request["messages"]
    assert "teaching checks" in system["content"]
    assert "Bengali" in system["content"] and "vowel marks" in system["content"]
    instructions, picture = user["content"]
    assert (
        "Return exactly 2 regions"
        in json.loads(instructions["text"])["task"]["measurement_guidance"]
    )
    assert base64.b64decode(picture["image_url"]["url"].split(",")[1]) == png
    assert "measurement_guidance" not in task
    assert _schema(request)["regions"]["type"] == "array"
    patch = prompts.sarvam_body(
        "SelectorPatch", {"correction_ids": ["cell"]}, correction=True, png=png
    )
    region = _schema(patch)["regions"]
    assert region["type"] == "object" and region["required"] == ["cell"]
    assert set(region["properties"]["cell"]["properties"]) == {"boxes", "polygons", "pixel_mode"}
    with pytest.raises(ValueError):
        prompts.sarvam_body("SelectorPatch", task, correction=True, png=png)
    with pytest.raises(ValueError):
        prompts.sarvam_body("Annotation", task)
    with pytest.raises(ValueError):
        prompts.sarvam_body("SceneDirection", _task(), png=png)


def test_a_changed_request_cannot_mutate_frozen_schema_for_other_scenes():
    body = prompts.sarvam_body("SceneDirection", _task())
    _schema(body)["scene"]["properties"].clear()
    again = prompts.sarvam_body("SceneDirection", _task())
    assert "moments" in _schema(again)["scene"]["properties"]
    legacy = prompts.sarvam_body("SceneDirection", _task(), classic=True)
    assert "beats" in _schema(legacy)["scene"]["properties"]
    assert "master_prompt" in _schema(legacy)["design"]["properties"]
    assert len(json.dumps(again)) < len(json.dumps(legacy))


def test_chemical_handoff_guidance_is_confined_to_the_relevant_lesson():
    from chalk.brief import wrong_synapse_path

    job = _task()

    def system():
        return prompts.sarvam_body("SceneDirection", job)["messages"][0]["content"]

    assert "electrical change in the receiver" in system()
    job["topic"] = "Why does an electrical circuit need a closed path?"
    assert "electrical change in the receiver" not in system()
    assert wrong_synapse_path("The signal stays chemical, not electrical.")
    assert wrong_synapse_path("Chemicals, not wires, deliver every message.")
    assert not wrong_synapse_path("Chemical messengers in this gap change the receiver's voltage.")
