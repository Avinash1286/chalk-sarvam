"""Cross-domain checks of the actual author and painter requests."""

import json

import pytest

from chalk.brief import lesson_brief, neuron_pair
from chalk.lesson import LessonRequest
from chalk.storyboard import adapter, inkling, planning, prompts
from chalk.storyboard.direction_turn import scene_preflight
from chalk.storyboard.illustration import VIEWS, illustration_direction, view_of
from tests.storyboard_fixtures import direction


def _job(topic, title="THE SAME WHOLE"):
    brief = lesson_brief(LessonRequest(topic=topic, seconds=60))
    return {
        "topic": topic,
        "quality_contract": brief["quality_contract"],
        "scene_plan": dict(
            id="s01",
            title=title,
            micro_idea=topic,
            visual_topology="Two matching views of a single example.",
            handoff_question="",
            claims_risk="low",
        ),
        "lesson_plan": dict(visual_conventions=[], heading_placement={"alignment": "center"}),
        "target_seconds": 60,
        "target_word_count": 132,
    }


@pytest.mark.parametrize(
    "topic",
    [
        "How do bicycle rim brakes work?",
        "Backpropagation in neural networks",
        "How does a perceptron work?",
        "How do biological cells communicate using hormones?",
        "How do brain regions communicate?",
        "What is a corporate DNA metaphor?",
        "How did trade routes change over time?",
        "When do I use the past tense?",
        "Why is a half equal to two quarters?",
        "How does a binary search work?",
        "वर्षा कैसे होती है?",
    ],
)
def test_unrelated_subjects_never_receive_a_synapse_or_membrane_example(topic):
    job = _job(topic)
    assert not neuron_pair(topic)
    for step in ["LessonPlan", "SceneDirection", "SceneDesign"]:
        contents = json.dumps(prompts.sarvam_body(step, job)["messages"]).lower()
        for term in (
            "multipolar",
            "axon",
            "neurotransmitter",
            "synaptic",
            "bilayer_channel",
            "membrane gate",
        ):
            assert term not in contents
    # A focused topic may carry prose instead of a list of rule dictionaries.
    art = illustration_direction(job, {"graphics": [], "composition": "Two views of the subject."})
    assert "axon" not in art


@pytest.mark.parametrize(
    "view,relationship",
    [
        ("structure", "The hinge joins the lever to its support."),
        ("process", "The two pads make contact with the rotating rim."),
        ("comparison", "Both outlines start at the same baseline."),
        ("quantity", "The shaded regions cover equal areas."),
        ("worked example", "The output retains the first digit."),
        ("decision", "The upper path keeps the larger values."),
        ("feedback", "The output returns to the left input."),
        ("map", "Both routes meet at the river crossing."),
        ("timeline", "The second interval overlaps the first."),
        ("language", "The speaker faces the listener."),
        ("argument", "The last case contradicts the claim."),
    ],
)
def test_view_relationship_reaches_the_actual_painter_request(tmp_path, view, relationship):
    job = _job("How can two views show the same relationship?")
    raw = direction(
        job["scene_plan"],
        ["Consider the first case.", "Here is the second case."],
        [
            ("First view.", "#9ED2FF", [90, 250, 350, 240]),
            ("Second view.", "#CBB5FF", [550, 250, 350, 240]),
        ],
    )
    raw["design"]["visual_hierarchy"] = f"{view} | {relationship}"
    draft = inkling.expand_direction(raw, job)
    _, wire = adapter.freeze_direction(job, draft["scene"], draft["design"], tmp_path)
    composition = json.loads(wire)["composition"]
    assert VIEWS[view] in composition
    assert relationship in composition
    assert f"{view} |" not in composition
    assert "synapse" not in composition
    old = dict(draft["scene"], illustration_version=3)
    assert VIEWS[view] not in illustration_direction(old, draft["design"])


def test_unlisted_view_is_still_valid_and_has_no_painted_instruction():
    assert view_of("Follow the melody across two staves.") == ("", "")
    assert view_of("score | Draw the rest in the upper staff.") == ("", "")
    assert view_of("map | ") == ("", "")


@pytest.mark.parametrize(
    "title", ["pH and H⁺", "pH", "NaCl", "mRNA", "Compare x and X", "pH का मान"]
)
@pytest.mark.parametrize("cue", ["title", "b2"])
def test_exact_case_survives_preflight_and_title_repair(tmp_path, title, cue):
    job = _job("How does acidity change with concentration?", title)
    plan = job["scene_plan"]
    assert scene_preflight(plan)["sole_title"] == title
    raw = direction(
        plan,
        ["Compare two solutions.", "Their acidity differs."],
        [
            ("First solution.", "#9ED2FF", [90, 250, 350, 240]),
            ("Second solution.", "#CBB5FF", [550, 250, 350, 240]),
        ],
    )
    raw["scene"]["heading_beat_id"] = cue
    raw["design"]["texts"][0]["beat_id"] = cue
    draft = inkling.expand_direction(raw, job)
    result = planning.auto_repair_design(draft["design"], draft["scene"])
    assert result["texts"][0]["text"] == title
    lesson = dict(job["lesson_plan"], scenes=[dict(plan, target_words=10)])
    value = planning.pre_repair_structured_response("SceneDirection", draft)
    checked = planning.check_scene_direction(value, lesson, 0, "1536x864", "high")
    assert checked["scene"]["title"] == title
    assert checked["design"]["texts"][0]["text"] == title
    assert f"heading {title} above" in checked["design"]["master_prompt"]
    if cue == "b2":
        assert checked["scene"]["beats"][1]["painted_text"] == [title]
    director, wire = adapter.freeze_direction(job, checked["scene"], checked["design"], tmp_path)
    assert director["heading"]["text"] == title
    assert director["heading_beat_id"] == cue
    assert f"“{title}”" in json.loads(wire)["composition"]
    prompt = json.loads((tmp_path / "board_prompt.json").read_bytes())
    assert prompt["typography"]["main_heading"]["text"] == title


def test_fresh_exact_prose_heading_does_not_get_capitalized():
    title = "A falling stone"
    raw = {
        "scene": {"title": title},
        "design": {"texts": [{"text": title, "relative_size": "title"}]},
    }
    draft = planning.pre_repair_structured_response("SceneDirection", raw)
    assert draft["scene"]["title"] == title
    assert draft["design"]["texts"][0]["text"] == title


@pytest.mark.parametrize(
    "topic",
    [
        "Compare artificial and biological neurons communicating",
        "How does synaptic plasticity change memory?",
        "How do gap junctions let neurons communicate?",
        "How do inhibitory synapses affect firing?",
    ],
)
def test_specialized_questions_do_not_force_a_single_introductory_example(topic):
    job = _job(topic)
    assert not neuron_pair(topic)
    wire = prompts.sarvam_body("SceneDirection", job)
    guide = json.loads(wire["messages"][1]["content"])["scene_preflight"]
    assert "this_view" not in guide and "spoken_vocabulary" not in guide


@pytest.mark.parametrize(
    "topic,spoken,leaked",
    [
        (
            "Why is one half equal to two quarters?",
            "Both quarters are filled sky-blue. The blue area is unchanged.",
            False,
        ),
        ("Which subset contains more values?", "Compare the red and blue regions.", False),
        ("How do neurons communicate?", "A blue circle sends a signal to the yellow circle.", True),
    ],
)
def test_color_can_identify_quantitative_evidence(topic, spoken, leaked):
    from chalk.storyboard.director import _reads_palette

    job = _job(topic)
    job["lesson_plan"].update(
        title=topic,
        hook_object="One example",
        lesson_arc={"aha_sentence": topic},
        visual_conventions=["sky-blue, blue, yellow, red"],
    )
    assert _reads_palette(job, spoken) is leaked
