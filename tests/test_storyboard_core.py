"""Joint-scene and multilingual invariants before requesting narration or artwork."""

import hashlib
import json
from pathlib import Path

import pytest

from chalk.languages import LANGUAGES
from chalk.storyboard import planning
from chalk.storyboard.core import (
    PlanError,
    anchor_token_span,
    phrase_matches,
    script_tokens,
    utterances,
)
from chalk.storyboard.direction_turn import DirectionCorrection, scene_preflight
from chalk.storyboard.projection import compact_board, prompt_bytes
from chalk.storyboard.script_review import check_fast_script_review, scene_visuals_unchanged


@pytest.fixture
def board():
    return json.loads(Path(planning.__file__).with_name("example.json").read_bytes())


@pytest.mark.parametrize(
    ("detail", "expected"),
    [
        (False, "3988ba5715429690e038a15b843ebd0755f1163db0019f6b8861c644ec9341db"),
        (True, "8b41f39a802aadc39b37e0fdcb0048942395f257b770ad6e9fd10c1d329e7454"),
    ],
)
def test_full_and_compact_artist_bytes(board, detail, expected):
    scene = {
        "heading_layout": "center",
        "pipeline_version": 17,
        "accuracy_constraints": [],
        "visual_conventions": [],
        "detailed_image_direction": detail,
    }
    full = planning.image_request(board, scene, "1536x864", "medium")
    archived = (json.dumps(full, ensure_ascii=False, indent=2) + "\n").encode()
    assert hashlib.sha256(archived).hexdigest() == expected
    wire = prompt_bytes(compact_board(full))
    assert (
        hashlib.sha256(wire).hexdigest()
        == "034d9fa80acd7db4869cee229e5875c2cdb239df3cf073951d86ae840a256656"
    )
    assert (json.dumps(full, ensure_ascii=False, indent=2) + "\n").encode() == archived


@pytest.mark.parametrize("code", LANGUAGES)
def test_words_cues_and_spoken_language(code):
    # These words include vowel signs, viramas, and precomposed and decomposed nukta.
    profile = LANGUAGES[code]
    word = profile.native_name
    narration = f"{word} one {word} two."
    assert len(script_tokens(narration)) == 4
    assert phrase_matches(narration, f"{word} two") == [(2, 4)]
    assert anchor_token_span(narration, dict(phrase=word, occurrence=2)) == (2, 3)
    scene = dict(
        id="s01", narration=narration, beats=[{"phrase": f"{word} one"}, {"phrase": f"{word} two"}]
    )
    assert [u["text"] for u in utterances(scene, 1)] == [f"{word} one", f"{word} two."]
    story = scene_preflight(
        dict(
            id="s01",
            language=code,
            title="Neuron",
            target_words=42,
            handoff_question=f"{word} one?",
        )
    )["spoken_story"]
    assert f"conversational {profile.name}" in story and "Aim for 40 words" in story
    assert "wet towel" not in story


def test_repeated_indic_phrase_expands_at_a_word_boundary():
    scene = {
        "narration": "यह कोशिका संकेत देती है। अगली कोशिका संकेत लेती है।",
        "beats": [{"id": "b1", "phrase": "कोशिका संकेत"}, {"id": "b2", "phrase": "अगली कोशिका"}],
    }
    planning._repair_scene_beats(scene)
    assert scene["beats"][0]["phrase"] == "कोशिका संकेत देती"
    assert phrase_matches(scene["narration"], scene["beats"][0]["phrase"]) == [(1, 4)]


def test_plan_normalization_keeps_the_last_clause_of_each_creative_field(orbit):
    text = "The path bends toward the center of Earth. " * 50 + "The surface curves away."
    arc = orbit["lesson_arc"]
    for name in ("aha_sentence", "core_misconception", "running_example", "analogy_map"):
        arc[name] = text
    orbit["hook_object"] = text
    for field in ("micro_idea", "opens_on", "handoff_question", "visual_topology"):
        orbit["scenes"][0][field] = text
    normalized = planning.pre_repair_structured_response("LessonPlan", orbit)
    assert normalized["lesson_arc"] == arc
    assert normalized["hook_object"] == text
    assert normalized["scenes"][0] == orbit["scenes"][0]


def test_joint_direction_preserves_all_cues_and_their_artwork(board):
    lines = [
        "A channel opens in the membrane.",
        "Charged ions come in.",
        "The voltage rises toward the threshold.",
        "That flow of charge changes the voltage.",
        "The neuron fires a signal",
        "when the threshold is reached.",
    ]
    beats = [
        {
            "id": g["beat_id"],
            "graphic_ids": [g["id"]],
            "illustration": g["description"],
            "painted_text": [
                label["text"] for label in board["texts"] if label["beat_id"] == g["beat_id"]
            ],
            "phrase": " ".join(line.split()[:3]),
        }
        for g, line in zip(board["graphics"], lines, strict=True)
    ]
    scene = {
        "id": "s01",
        "title": "Membrane gate",
        "learning_goal": "Explain a signal",
        "visual_explanation": board["composition"],
        "accuracy_constraints": ["Show ions outside the gate."],
        "heading_beat_id": "title",
        "narration": " ".join(lines),
        "beats": list(reversed(beats)),
    }
    plan = {
        "scenes": [
            {
                "id": "s01",
                "target_words": len(script_tokens(scene["narration"])),
                "claims_risk": "high",
            }
        ],
        "heading_placement": {"alignment": "center"},
        "visual_conventions": ["Keep ions coral."],
    }
    original = {"scene": scene, "design": board}
    repaired = planning.pre_repair_structured_response("SceneDirection", original)
    checked = planning.check_scene_direction(repaired, plan, 0, "1536x864", "high")
    before = checked["scene"]
    assert before["claims_risk"] == "high"
    assert before["beats"] == beats and before["title"] == "MEMBRANE GATE"
    assert before["narration"] == scene["narration"]
    assert checked["design"]["texts"] == board["texts"]
    fixed = DirectionCorrection(checked, None).apply(
        {"narration": before["narration"], "phrases": [b["phrase"] for b in beats]}
    )
    assert scene_visuals_unchanged(before, fixed["scene"])
    fixed["scene"]["beats"][0]["phrase"] = "missing phrase"
    with pytest.raises(PlanError, match="appeared 0 times"):
        planning.check_scene_direction(fixed, plan, 0, "1536x864", "high", final_layout=True)
    issue = {
        "scene_id": "s01",
        "quote": "a different script",
        "reasoning": "There are no such words.",
        "suggested_correction": "Omit.",
    }
    with pytest.raises(PlanError, match="verbatim"):
        check_fast_script_review({"issues": [issue]}, {"scenes": [before]}, {"s01"})
