"""Exercise the joint scene turn against recorded, isolated HTTP exchanges."""

import json
from copy import deepcopy

import httpx
import pytest

from chalk.lesson import LessonRequest
from chalk.planning import director_inputs, normalize_plan
from chalk.run import RunError
from chalk.sarvam import ENDPOINT, MODEL
from chalk.storyboard.director import (
    _restore_metadata,
    check_subject,
    complete_design,
    direct,
    verbalize,
)
from chalk.storyboard.inkling import expand_direction
from chalk.storyboard.planning import SceneDirection
from tests.storyboard_fixtures import direction as compact

KEY = "offline-scene-request"
DRAWINGS = [
    ("A round stone beside the edge of a steep cliff.", "#f95238", (180, 320, 230, 175)),
    ("A stone falling straight below the edge of a steep cliff.", "#f95238", (625, 260, 180, 290)),
]
FALLING = (
    "Drop a stone from a cliff and watch where it lands. It falls straight down.",
    "Gravity pulls the stone toward Earth, so it falls to the ground. But gravity is still there in space. How does a satellite stay up?",
)
UNRELATED = (
    "Why does a wet towel dry faster in a breeze? Liquid water escapes into the air as water vapor.",
    "Moving air carries away that water vapor, letting more water escape into the breeze until the towel is completely dry.",
)


@pytest.fixture
def job(orbit):
    request = LessonRequest(topic="Why do satellites orbit?", seconds=60)
    return director_inputs(normalize_plan(orbit, request), request)[0]


def direction(plan, phrases, drawings):
    """Expand the current provider shape to exercise canonical direction recovery."""
    return expand_direction(compact(plan, phrases, drawings), {"scene_plan": plan})


def mock(calls, *answers):
    def respond(request: httpx.Request):
        assert str(request.url) == ENDPOINT
        body = json.loads(request.content)
        assert body["model"] == MODEL and not body["stream"]
        assert body["response_format"]["json_schema"]["strict"]
        calls.append(json.loads(body["messages"][1]["content"]))
        value = answers[len(calls) - 1]
        if isinstance(value, httpx.Response):
            return value
        message = {"role": "assistant", "content": json.dumps(value, ensure_ascii=False)}
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": message}],
                "usage": {"total_tokens": 50},
            },
        )

    return httpx.Client(transport=httpx.MockTransport(respond))


def test_one_direction_claims_both_story_and_artwork_with_no_duplicate_on_resume(job, tmp_path):
    draft = compact(job["scene_plan"], FALLING, DRAWINGS)
    calls = []
    with mock(calls, draft) as client:
        result = direct(client, KEY, job, tmp_path)
        assert result == direct(client, KEY, job, tmp_path)
        assert complete_design(client, KEY, job, tmp_path, result) == result
        assert (tmp_path / "direction" / "receipt.json").is_file()
        frozen = tmp_path / "direction.json"
        assert json.loads(frozen.read_bytes()) == result
        frozen.write_bytes(b"{}")
        with pytest.raises(RunError, match="No overwrite"):
            direct(client, KEY, job, tmp_path)
    assert [c["stage"] for c in calls] == ["SceneDirection"]
    assert calls[0]["task"]["scene_plan"] == job["scene_plan"]
    assert result["scene"]["narration"] == " ".join(FALLING)
    assert [b["graphic_ids"] for b in result["scene"]["beats"]] == [["part1"], ["part2"]]
    assert [g["beat_id"] for g in result["design"]["graphics"]] == ["b1", "b2"]


@pytest.mark.parametrize("reason", ["stop", "length"])
def test_director_keeps_long_plan_fields_and_art_notes_in_one_turn(job, tmp_path, reason):
    plan = job["scene_plan"]
    plan["micro_idea"] = "The stone is attracted to Earth. " * 30 + "Its path bends."
    plan["visual_topology"] = "Use a single continuous cliff edge. " * 62 + "Match the slope."
    plan["handoff_question"] = "At the same height above Earth, " * 9 + "what happens next?"
    draft = compact(plan, FALLING, DRAWINGS)
    draft["scene"]["beats"][0]["illustration"] = plan["visual_topology"]
    draft["design"]["graphics"][0]["description"] = plan["visual_topology"]
    draft["design"]["reading_path"] = "Start above the cliff. " * 45 + "Finish at the ground."
    choice = {"message": {"content": json.dumps(draft)}, "finish_reason": reason}
    with mock(calls := [], httpx.Response(200, json={"choices": [choice]})) as client:
        result = direct(client, KEY, job, tmp_path)
        assert direct(client, KEY, job, tmp_path) == result
    assert len(calls) == 1
    assert result["scene"]["learning_goal"] == plan["micro_idea"]
    assert result["scene"]["handoff_question"] == plan["handoff_question"]
    assert result["scene"]["visual_explanation"] == plan["visual_topology"]
    assert result["scene"]["beats"][0]["illustration"] == plan["visual_topology"]
    assert result["design"]["graphics"][0]["description"] == plan["visual_topology"]
    assert result["design"]["reading_path"] == draft["design"]["reading_path"]


def test_off_topic_first_draft_cannot_win_on_word_count_or_downgrade_review(job, tmp_path):
    wrong = direction(job["scene_plan"], UNRELATED, DRAWINGS)
    wrong["scene"]["claims_risk"] = "high"
    correction = direction(job["scene_plan"], FALLING, DRAWINGS)
    correction["scene"]["narration"] += (
        " An orbiting satellite moves sideways so fast that the ground curves away as it falls."
        " The satellite keeps falling around Earth and that is why it stays in orbit."
    )
    calls = []
    with mock(calls, wrong, correction) as client:
        result = direct(client, KEY, job, tmp_path)
        assert result == direct(client, KEY, job, tmp_path)
    assert [c["stage"] for c in calls] == ["SceneDirection"] * 2
    assert "subject" in calls[1]["task"]["validation_feedback"]
    assert "pacing_revision" not in calls[1]["task"]
    assert "towel" not in json.dumps(calls[1]).lower()
    assert result["scene"]["narration"] == correction["scene"]["narration"]
    assert result["scene"]["claims_risk"] == "high"


def test_unrelated_audio_and_bad_correction_block_all_media_across_resumes(job, tmp_path):
    wrong = direction(job["scene_plan"], UNRELATED, DRAWINGS)
    calls = []
    with mock(calls, wrong, wrong) as client:
        for _ in range(2):
            with pytest.raises(RunError, match="No media submitted"):
                direct(client, KEY, job, tmp_path)
    assert len(calls) == 2
    assert not (tmp_path / "direction.json").exists()
    assert not (tmp_path / "board.json").exists()
    assert not (tmp_path / "narration.wav").exists()


def test_cue_only_correction_preserves_original_design(job, tmp_path):
    draft = direction(job["scene_plan"], FALLING, DRAWINGS)
    patch = {
        "narration": draft["scene"]["narration"],
        "phrases": [beat["phrase"] for beat in draft["scene"]["beats"]],
    }
    draft["scene"]["beats"][0]["phrase"] = "this isn't in the script"
    calls = []
    with mock(calls, draft, patch) as client:
        result = direct(client, KEY, job, tmp_path)
    assert [c["stage"] for c in calls] == ["SceneDirection", "OpeningCue"]
    assert result["design"]["composition"] == draft["design"]["composition"]
    assert result["scene"]["beats"][0]["phrase"] == patch["phrases"][0]


def test_only_missing_design_requests_an_artist_after_review(job, tmp_path):
    draft = direction(job["scene_plan"], FALLING, DRAWINGS)
    calls = []
    with mock(calls, draft) as client:
        result = direct(client, KEY, job, tmp_path)
    design = deepcopy(result["design"])
    result.update(design=None, repaired=True)
    with mock(calls := [], design) as client:
        restored = complete_design(client, KEY, job, tmp_path, result)
        assert restored == complete_design(client, KEY, job, tmp_path, result)
    assert restored == dict(scene=result["scene"], design=design)
    assert [c["stage"] for c in calls] == ["SceneDesign"]
    assert calls[0]["task"]["beat_evidence"] == result["scene"]["beats"]


def test_unsettled_receipt_never_authorizes_a_correction(job, tmp_path):
    calls = []
    with mock(calls, httpx.Response(503)) as client:
        with pytest.raises(RunError, match="Sarvam HTTP 503"):
            direct(client, KEY, job, tmp_path)
        with pytest.raises(RunError, match="Unsettled"):
            direct(client, KEY, job, tmp_path)
    assert len(calls) == 1


def test_spoken_notation_applies_to_narration_and_anchor_before_timing(job):
    scene = {"narration": "A square covers 9 cm².", "beats": [{"phrase": "covers 9 cm²"}]}
    verbalize(job, scene)
    assert scene["narration"] == "A square covers 9 square centimeters."
    assert scene["beats"][0]["phrase"] == "covers 9 square centimeters"


def test_language_selection_prevents_an_english_reading_of_hindi_teacher_notes(job):
    job["language"] = "hi-IN"
    with pytest.raises(ValueError, match="Devanagari"):
        check_subject(job, {"id": "s01", "narration": " ".join(FALLING)})
    check_subject(job, {"id": "s01", "narration": "एक पत्थर गिरता है क्योंकि पृथ्वी उसे अपनी ओर खींचती है।"})


def test_crossing_connector_is_the_only_requested_layout_correction(job, tmp_path):
    draft = direction(job["scene_plan"], FALLING, DRAWINGS)
    scene, design = draft["scene"], draft["design"]
    scene["beats"].append(
        {
            "id": "b3",
            "phrase": "But gravity is still",
            "illustration": "The pull between the two views.",
        }
    )
    design["graphics"].append(
        {
            "id": "shaft",
            "beat_id": "b3",
            "kind": "arrow",
            "bounds": {"x": 230, "y": 390, "width": 365, "height": 24},
            "description": "A black horizontal arrow connecting the stone to its new position.",
            "fill_color": "#080808",
            "internal_details": [],
            "source_id": "part1",
            "destination_id": "part2",
            "arrow_route": "A straight arrow pointing from the left stone toward the right.",
        }
    )
    patch = {
        "id": "shaft",
        "bounds": {"x": 460, "y": 390, "width": 120, "height": 24},
        "arrow_route": "A horizontal right arrow from x460 to x580 along y400 in the white lane.",
        "description": "A black arrow pointing from left to right.",
        "internal_details": [],
        "master_prompt": design["master_prompt"] + " Draw one arrow through the gutter at y400.",
        "layout_constraints": design["layout_constraints"],
        "acceptance_checks": design["acceptance_checks"],
    }
    calls = []
    with mock(calls, draft, patch) as client:
        result = direct(client, KEY, job, tmp_path)
    assert [c["stage"] for c in calls] == ["SceneDirection", "ConnectorRoute"]
    assert calls[1]["task"]["correct_only"] == "shaft"
    assert result["scene"]["narration"] == " ".join(FALLING)
    assert result["design"]["graphics"][-1]["bounds"] == patch["bounds"]


def test_pacing_adjustment_can_retain_verified_original_after_invalid_correction(job, tmp_path):
    draft = direction(job["scene_plan"], FALLING, DRAWINGS)
    draft["scene"]["narration"] += (
        " Its motion moves it forward at the same time, so the path keeps curving."
    )
    calls = []
    with mock(calls, draft, {}) as client:
        result = direct(client, KEY, job, tmp_path)
        assert result == direct(client, KEY, job, tmp_path)
    assert len(calls) == 2
    assert result["scene"]["narration"] == draft["scene"]["narration"]


@pytest.mark.parametrize("refusal", [None, "declined"])
def test_empty_pacing_correction_retains_verified_script_unless_refused(job, tmp_path, refusal):
    draft = compact(
        job["scene_plan"], ["Drop a stone from a cliff.", "Gravity pulls the stone down."], DRAWINGS
    )
    reply = httpx.Response(
        200,
        json={
            "choices": [{"finish_reason": "stop", "message": {"content": "", "refusal": refusal}}]
        },
    )
    with mock(calls := [], draft, reply) as client:
        for _ in range(2):
            if refusal:
                with pytest.raises(RunError, match="Direction failed"):
                    direct(client, KEY, job, tmp_path)
            else:
                result = direct(client, KEY, job, tmp_path)
                assert result["scene"]["narration"] == draft["scene"]["narration"]
    assert [call["stage"] for call in calls] == ["SceneDirection", "PacingEdit"]


def test_refusal_is_not_a_correctable_creative_error(job, tmp_path):
    reply = httpx.Response(
        200, json={"choices": [{"finish_reason": "content_filter", "message": {"content": ""}}]}
    )
    calls = []
    with mock(calls, reply) as client:
        with pytest.raises(RunError, match="generation_stopped"):
            direct(client, KEY, job, tmp_path)
    assert len(calls) == 1


@pytest.mark.parametrize("legacy_limits", [False, True])
def test_archived_wire_receipt_can_be_rechecked_but_not_replaced(job, tmp_path, legacy_limits):
    """An interrupted request may predate a compact response projection."""
    from chalk.paid import exchange
    from chalk.storyboard.prompts import sarvam_body

    payload = {k: v for k, v in job.items() if k != "target_word_count"}
    payload["validation_feedback"] = ""
    body = sarvam_body("SceneDirection", payload, legacy_limits=legacy_limits)
    assert ("maxLength=2000" in json.dumps(body["response_format"])) == legacy_limits
    draft = direction(job["scene_plan"], FALLING, DRAWINGS)
    calls = []
    path = tmp_path / "direction"
    with mock(calls, draft) as client:
        exchange(path, client=client, key=KEY, url=ENDPOINT, body=body)
        result = direct(client, KEY, job, tmp_path)
        assert result["scene"]["narration"] == " ".join(FALLING)
        request = path / "request.json"
        request.write_bytes(request.read_bytes() + b" ")
        with pytest.raises(RunError, match="request changed"):
            direct(client, KEY, job, tmp_path)
    assert len(calls) == 1


def test_interrupted_old_answer_preserves_detail_but_existing_derivatives_stay_frozen(
    job, tmp_path
):
    from chalk.paid import exchange
    from chalk.run import _encode
    from chalk.storyboard.prompts import sarvam_body

    payload = {k: v for k, v in job.items() if k != "target_word_count"}
    payload["validation_feedback"] = ""
    body = sarvam_body("SceneDirection", payload, legacy_limits=True)
    draft = direction(job["scene_plan"], FALLING, DRAWINGS)
    handoff = "At the same height above Earth, " * 9 + "what happens next?"
    draft["scene"]["handoff_question"] = handoff
    with mock(calls := [], draft) as client:
        exchange(tmp_path / "direction", client=client, key=KEY, url=ENDPOINT, body=body)
        value = direct(client, KEY, job, tmp_path)
        assert value["scene"]["handoff_question"] == handoff
        assert direct(client, KEY, job, tmp_path) == value
        value["scene"]["handoff_question"] = handoff[:160].strip()
        (tmp_path / "direction.json").write_bytes(_encode(value))
        assert direct(client, KEY, job, tmp_path) == value
        assert len(calls) == 1


def test_preserve_one_copy_of_the_authorized_handoff(job):
    question = job["scene_plan"]["handoff_question"]
    scene = {"narration": f"The stone falls. {question}\n\n{question}  ", "beats": []}
    verbalize(job, scene)
    assert scene["narration"] == f"The stone falls. {question}"


def test_private_drafting_debate_is_not_a_design(job, tmp_path):
    bad = direction(job["scene_plan"], FALLING, DRAWINGS)
    bad["design"]["master_prompt"] += (
        " Wait requirement says keep all the diagrams above this line."
    )
    fresh = direction(job["scene_plan"], FALLING, DRAWINGS)
    with mock(calls := [], bad, fresh) as client:
        result = direct(client, KEY, job, tmp_path)
    assert len(calls) == 2
    assert result["design"]["master_prompt"] == fresh["design"]["master_prompt"]


def test_spoken_explanation_avoids_private_drawing_palette(job):
    scene = dict(
        id="s01", narration="The satellite is a sky-blue oval and gravity is a lavender arrow."
    )
    job["lesson_plan"]["visual_conventions"] = ["Sky-blue oval satellite, lavender arrow."]
    with pytest.raises(ValueError, match="visual design"):
        check_subject(job, scene)
    job["topic"] = "What do the sky-blue oval and lavender arrow mean in an orbit drawing?"
    check_subject(job, scene)


def test_spoken_explanation_recognizes_palette_in_camera_notes(job):
    job["lesson_plan"]["visual_conventions"] = ["Satellite #F68E8E. Orbit #8CE09C."]
    job["scene_plan"]["opens_on"] = "A red dot marks the satellite."
    scene = dict(id="s01", narration="The red dot moves around the Earth.")
    with pytest.raises(ValueError, match="visual design"):
        check_subject(job, scene)
    job["topic"] = "How does the red dot show the satellite's position?"
    check_subject(job, scene)


@pytest.mark.parametrize("correction", ["same", "unrelated", "clean"])
def test_last_chance_color_reference_keeps_a_verified_explanation(job, tmp_path, correction):
    job["scene_plan"]["opens_on"] = "A red dot marks the stone at the edge."
    pointing = (FALLING[0].replace("a stone", "a stone marked by the red dot"), FALLING[1])
    draft = direction(job["scene_plan"], pointing, DRAWINGS)
    second = {"same": pointing, "unrelated": UNRELATED, "clean": FALLING}[correction]
    with mock(calls := [], draft, direction(job["scene_plan"], second, DRAWINGS)) as client:
        result = direct(client, KEY, job, tmp_path)
        assert direct(client, KEY, job, tmp_path) == result
    assert len(calls) == 2
    assert "visual design notes" in calls[1]["task"]["validation_feedback"]
    expected = FALLING if correction == "clean" else pointing
    assert result["scene"]["narration"] == " ".join(expected)


@pytest.mark.parametrize(
    "speech",
    [
        "Draw a red dot to mark the satellite's position. Gravity pulls the satellite down.",
        "The red dot is a satellite with fill_color #FF0000.",
        "The red dot is a droplet on the towel. The damp cloth dries in a breeze.",
    ],
)
def test_last_chance_color_reference_never_excuses_production_notes_or_wrong_subject(job, speech):
    job["scene_plan"]["opens_on"] = "A red dot marks the satellite."
    with pytest.raises(ValueError):
        check_subject(job, {"id": "s01", "narration": speech}, warnings=[])


def test_pacing_correction_keeps_the_original_explanation(job, tmp_path):
    short = compact(
        job["scene_plan"], ["Drop a stone from a cliff.", "Gravity pulls the stone down."], DRAWINGS
    )
    fixed = {"narration": " ".join(FALLING)}
    calls = []
    with mock(calls, short, fixed) as client:
        result = direct(client, KEY, job, tmp_path)
        assert direct(client, KEY, job, tmp_path) == result
    assert [call["stage"] for call in calls] == ["SceneDirection", "PacingEdit"]
    assert "pacing_revision" not in calls[0]["task"]
    assert calls[1]["task"]["pacing_revision"]["spoken_draft"] == short["scene"]["narration"]
    assert result["scene"]["narration"] == " ".join(FALLING)


def test_unique_mixed_script_cue_recovers_exact_spoken_words(job):
    job["language"] = "hi-IN"
    text = "सिर्फ़ एक संकेत काफी नहीं। कई संकेत मिलकर असर दिखाते हैं।"
    scene = {"narration": text, "beats": [{"phrase": "कافی नहीं"}, {"phrase": "कई संकेत"}]}
    verbalize(job, scene)
    assert scene["narration"] == text
    assert [b["phrase"] for b in scene["beats"]] == ["काफी नहीं", "कई संकेत"]


@pytest.mark.parametrize(
    ("text", "cue"),
    [
        ("एक संकेत काफी नहीं। दो संकेत कभी नहीं।", "कافی नहीं"),
        ("एक संकेत काफी नहीं।", "कافی"),
        ("एक संकेत काफी नहीं।", "कभी नहीं"),
        ("एक संकेत काफी नहीं।", "کافی नहीं"),
        ("एक संकेत काफी नहीं।", "दافی नहीं"),
        ("एक संकेत काफी नहीं।", "कافی हیں"),
        ("एक संकेत काफी नहीं।", "कافی भी"),
        ("एक संकेत कافی नहीं। दो संकेत काफी नहीं।", "कافی नहीं"),
    ],
)
def test_leave_uncorroborated_or_intentional_code_switches_for_cue_validation(job, text, cue):
    job["language"] = "hi-IN"
    scene = {"narration": text, "beats": [{"phrase": cue}]}
    verbalize(job, scene)
    assert scene["narration"] == text
    assert scene["beats"][0]["phrase"] == cue


def test_restore_empty_metadata_only_from_real_paint_and_plan(job):
    value = direction(job["scene_plan"], FALLING, DRAWINGS)
    original_design = deepcopy(value["design"])
    scene = value["scene"]
    scene["beats"][0]["illustration"] = ""
    long_illustration = "Keep the stone aligned to the edge of the cliff. " * 25
    scene["beats"][1]["illustration"] = long_illustration
    scene["beats"].append(
        {"id": "b3", "phrase": "How does a satellite", "graphic_ids": [], "painted_text": []}
    )
    scene.update(accuracy_constraints=[], visual_explanation=" ")
    job["quality_contract"]["relevant_subject_rules"] = [
        {"requirement": "Show the correct direction of gravity."}
    ]
    _restore_metadata(value, job)
    assert scene["narration"] == " ".join(FALLING)
    assert scene["accuracy_constraints"] == ["Show the correct direction of gravity."]
    assert scene["visual_explanation"] == job["scene_plan"]["visual_topology"]
    assert [b["id"] for b in scene["beats"]] == ["b1", "b2"]
    assert [b["illustration"] for b in scene["beats"]] == [
        "Reveal " + DRAWINGS[0][0],
        long_illustration,
    ]
    assert original_design == value["design"]


@pytest.mark.parametrize(
    ("section", "field", "bad"),
    [
        ("design", "graphics", None),
        ("design", "graphics", [None]),
        ("design", "graphics", [{}]),
        ("design", "graphics", [{"beat_id": [], "description": "Never treat a list as an owner."}]),
        ("design", "graphics", [{"beat_id": "b1", "description": {}}]),
        ("design", "texts", [{"beat_id": "b1", "text": None}]),
        ("scene", "beats", [{}]),
        ("scene", "beats", [{"id": []}]),
        ("scene", "beats", [{"id": "b1", "illustration": 123}]),
    ],
)
def test_malformed_link_does_not_erase_cues_or_escape_as_internal_exception(
    job, section, field, bad
):
    value = direction(job["scene_plan"], FALLING, DRAWINGS)
    value[section][field] = bad
    before = deepcopy(value)
    _restore_metadata(value, job)
    assert value == before
    with pytest.raises(ValueError):
        SceneDirection.model_validate(value)


def test_missing_plan_metadata_cannot_fabricate_replacement_rules():
    value = {"scene": {"accuracy_constraints": [], "beats": []}, "design": {}}
    before = deepcopy(value)
    for context in (
        {},
        {"quality_contract": None},
        {"quality_contract": {"relevant_subject_rules": [{}]}},
    ):
        _restore_metadata(value, context)
        assert value == before
