"""Check what the painter and the scene director actually see."""

import json

import pytest

from chalk.storyboard import adapter, inkling, projection, prompts
from chalk.storyboard.illustration import illustration_direction
from chalk.storyboard.lessons import quality_contract
from tests.storyboard_fixtures import direction

TOPIC = "How do neurons communicate?"
COLORS = [
    "Subject: Sending neuron. Sky blue (#9ED2FF).",
    "Subject: Receiving neuron. Lavender (#CBB5FF). Amber (#F7C948) sites.",
    "A private reminder to the artist.",
]


def _wire(tmp_path, number, layout, first, second, speech, *, title="THE GAP"):
    plan = dict(
        id=number,
        title=title,
        micro_idea="How a message crosses the gap",
        visual_topology=layout,
        handoff_question="",
        claims_risk="low",
    )
    job = dict(
        topic=TOPIC,
        lesson_plan=dict(
            visual_conventions=COLORS,
            heading_placement={"alignment": "center"},
        ),
        scene_plan=plan,
        quality_contract=quality_contract(TOPIC),
        target_seconds=60,
        target_word_count=132,
    )
    raw = direction(
        plan,
        speech,
        [
            (first, "#9ED2FF", [90, 250, 370, 240]),
            (second, "#CBB5FF", [540, 250, 360, 240]),
        ],
    )
    draft = inkling.expand_direction(raw, job)
    args = job, draft["scene"], draft["design"], tmp_path
    _, wire = adapter.freeze_direction(*args)
    assert wire == adapter.freeze_direction(*args)[1]
    full = json.loads((tmp_path / "board_prompt.json").read_bytes())
    assert full["visual_style"]["structure"] and full["exact_text_inventory"]["strings"] == [title]
    assert json.loads(wire) == projection.compact_board(full)
    assert "#" not in wire and "private reminder" not in wire and "part1" not in wire
    assert wire.count(f"“{title}”") == 1
    return json.loads(wire)["composition"]


def test_an_opening_does_not_depend_on_the_director_saying_soma(tmp_path):
    art = _wire(
        tmp_path,
        "s01",
        "Two nerve cells across a gap.",
        "Sending nerve cell with a long fiber.",
        "Receiving nerve cell with a branching end.",
        ["Two nerve cells face one another.", "A tiny gap separates these cells."],
    )
    assert "two COMPLETE textbook neurons" in art
    assert "in series" in art
    assert "tapered dendrites" in art and "slender axon" in art
    assert "sky blue sending" in art and "lavender receiving" in art
    assert "receptor" not in art and "vesicle" not in art
    assert "continuous strip of white" not in art


def test_release_view_keeps_the_actual_contacts_and_the_receiving_color(tmp_path):
    art = _wire(
        tmp_path,
        "s02",
        "Enlarged sending terminal opposite the receiving cell.",
        "Calcium entering the sending terminal.",
        "A vesicle fusing at the gap.",
        ["Calcium enters through an opening.", "Tiny sacs release chemical messengers."],
    )
    assert "omega-shaped pocket" in art and "channel in the side wall" in art
    assert "lavender receiving membrane" in art
    assert "whole multipolar" not in art.lower() and "seated" not in art


def test_binding_on_the_spoken_cue_and_no_added_inscriptions(tmp_path):
    art = _wire(
        tmp_path,
        "s03",
        "Close-up of a receiving cell.",
        "Free neurotransmitters in the gap.",
        "Receptor in a membrane.",
        ["Chemical messengers cross the gap.", "They bind to the receptor."],
        title="संदेश",
    )
    assert "matching messenger visibly in that pocket" in art
    assert "sending axon" not in art and "whole multipolar" not in art.lower()
    assert art.count("“") == 1


@pytest.mark.parametrize(
    ("subject", "layout", "key", "exclude"),
    [
        (
            TOPIC,
            "Unbound neurotransmitters cannot bind to the blocked receptor of a receiving cell.",
            "textbook",
            "Seat a matching",
        ),
        (TOPIC, "A vesicle inside an enlarged axon terminal.", "textbook", "whole multipolar"),
        (
            "Sensory neurons",
            "Sensory neuron with its cell body off the main axon.",
            "textbook",
            "multipolar",
        ),
        (
            "Explain neural networks",
            "An artificial neuron recognizes a handwritten eight.",
            "example",
            "axon",
        ),
        ("Current", "A battery, a switch and wires.", "bypass", "neuron"),
        ("Refraction", "A refracted ray leaves water.", "straight segments", "neuron"),
        ("Fractions", "Compare fractions.", "baselines", "neuron"),
    ],
)
def test_shapes_follow_the_actual_view(subject, layout, key, exclude):
    scene = dict(id="s01", review_brief=subject, quality_contract=quality_contract(subject))
    result = illustration_direction(scene, dict(composition=layout, graphics=[]))
    assert key in result and exclude not in result


def test_legacy_profile_is_reproducible_without_the_new_wide_view():
    scene = dict(
        id="s01",
        review_brief=TOPIC,
        quality_contract=quality_contract(TOPIC),
        illustration_version=1,
    )
    design = dict(composition="Sending nerve cell and receiving cell facing the gap.", graphics=[])
    assert "COMPLETE" not in illustration_direction(scene, design)
    assert "COMPLETE" in illustration_direction(dict(scene, illustration_version=2), design)
    assert "in series" not in illustration_direction(dict(scene, illustration_version=2), design)


def test_membrane_evidence_uses_only_this_scene():
    scene = dict(id="s03", review_brief=TOPIC, quality_contract=quality_contract(TOPIC))
    design = dict(composition="Ion flow through a receptor on the receiving terminal.", graphics=[])
    result = illustration_direction(scene, design)
    assert "passing ion inside" in result
    assert "sending axon" not in result
    assert "passing ion inside" not in illustration_direction(
        scene,
        dict(design, composition="A closed receptor blocks ion flow at the receiving terminal."),
    )
    design["composition"] = "A vesicle in the sending terminal"
    assert "omega-shaped" not in illustration_direction(scene, design)
    scene["visual_explanation"] = "A vesicle fuses with the outer surface."
    assert "omega-shaped" in illustration_direction(scene, design)
    scene["visual_explanation"] = "A vesicle cannot fuse with the surface."
    assert "omega-shaped" not in illustration_direction(scene, design)


def test_explanation_priorities_reach_the_last_user_message_in_hindi():
    job = dict(
        topic=TOPIC,
        scene_plan=dict(id="s02", target_words=38, visual_topology="Vesicles release messengers."),
    )
    body = prompts.sarvam_body("SceneDirection", job, language="hi-IN")
    guide = json.loads(body["messages"][-1]["content"])["scene_preflight"]
    assert "tiny sacs" in guide["this_view"]
    assert "beginner" in guide["listener"]
    assert "both sides before the verdict" in guide["visual_proof"]
    assert "Hindi" in guide["spoken_story"]
    job["notes"] = dict(mode="teach")
    body = prompts.sarvam_body("SceneDirection", job, language="hi-IN")
    assert "this_view" not in json.loads(body["messages"][-1]["content"])["scene_preflight"]
    assert "Stay inside the assigned step" not in body["messages"][0]["content"]
