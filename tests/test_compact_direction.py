"""Regression coverage for the scene wire projection and canonical reconstruction."""

import json
from copy import deepcopy

import pytest
from pydantic import ValidationError

from chalk.storyboard import adapter, compact, inkling, planning, prompts
from chalk.storyboard.director import _Turn
from tests.storyboard_fixtures import direction


def _sample():
    plan = dict(
        id="s01",
        title="A Falling Stone",
        target_words=27,
        micro_idea="Gravity pulls the stone down.",
        handoff_question="",
        claims_risk="low",
        visual_topology="Two views of a stone at the same scale.",
    )
    job = dict(
        topic="Why does the stone fall?",
        scene_plan=plan,
        lesson_plan={"heading_placement": {"alignment": "center"}, "visual_conventions": []},
        target_word_count=132,
        target_seconds=60,
        quality_contract={},
    )
    draft = direction(
        plan,
        ["A stone rests.", "It falls."],
        [
            ("A rough stone on a high ledge.", "#aaaaaa", (60, 225, 320, 340)),
            ("The same stone falling beside the ledge.", "#aaaaaa", (575, 300, 320, 340)),
        ],
        caption="Gravity",
    )
    sc, art = draft["scene"], draft["design"]
    del sc["beats"], sc["visual_explanation"]
    sc["narration"] = (
        "A stone sits still on the ledge. When it leaves the ledge, "
        "gravity keeps pulling it down. So the stone falls toward the ground."
    )
    sc["moments"] = {
        "b3": {"reveal": "Gravity label", "trigger": "gravity keeps pulling"},
        "b2": {"reveal": "The stone falls", "trigger": "When it leaves"},
        "b1": {"reveal": "The stone on the ledge", "trigger": "A stone sits still on the ledge."},
    }
    del art["master_prompt"], art["layout_constraints"], art["reading_path"]
    for g in art["graphics"]:
        for field in ("kind", "source_id", "destination_id", "arrow_route"):
            del g[field]
    art["labels"] = art.pop("texts")[1:]
    label = art["labels"][0]
    del label["alignment"]
    label["beat_id"] = "b3"
    art["connectors"] = []
    return job, draft


def test_projection_and_expansion_feed_one_immutable_board_and_narration(tmp_path):
    job, draft = _sample()
    spec = prompts.sarvam_body("SceneDirection", job)["response_format"]["json_schema"]["schema"]
    for name, obj in draft.items():
        assert set(obj) == set(spec["properties"][name]["properties"])
    value = inkling.expand_direction(deepcopy(draft), job)
    scene = value["scene"]
    assert [b["phrase"] for b in scene["beats"]] == [
        "A stone sits",
        "When it leaves",
        "gravity keeps pulling",
    ]
    assert scene["narration"].startswith("A stone sits still on the ledge. When it leaves")
    assert scene["narration"].endswith("toward the ground.")
    assert scene["beats"][2]["painted_text"] == ["Gravity"]
    assert value["design"]["texts"][0]["text"] == job["scene_plan"]["title"]
    planning.SceneDirection.model_validate(value)
    first = adapter.freeze_direction(job, scene, value["design"], tmp_path)
    assert first == adapter.freeze_direction(job, scene, value["design"], tmp_path)
    assert (tmp_path / "board_prompt.json").read_bytes() != (tmp_path / "prompt.json").read_bytes()


@pytest.mark.parametrize("broken", ["missing", "empty", "number"])
def test_malformed_moments_or_narration_cannot_synthesize_a_lesson(broken):
    job, draft = _sample()
    if broken == "missing":
        del draft["scene"]["moments"]["b1"]
    elif broken == "empty":
        draft["scene"]["narration"] = ""
    else:
        draft["scene"]["moments"]["b2"]["trigger"] = 5
    with pytest.raises(ValidationError):
        planning.SceneDirection.model_validate(inkling.expand_direction(draft, job))


def test_exact_repeated_lettering_is_one_text_item_and_arrows_survive():
    job, draft = _sample()
    art = draft["design"]
    g = dict(
        art["graphics"][1],
        id="word",
        beat_id="b3",
        description="Text label 'Gravity'",
        internal_details=[],
    )
    art["graphics"].append(g)
    art["connectors"].append(
        dict(
            g,
            id="path",
            kind="arrow",
            source_id="part1",
            destination_id="part2",
            description="An arrow to the falling stone.",
            arrow_route="Across the empty gutter.",
        )
    )
    del art["connectors"][0]["internal_details"]
    expanded = inkling.expand_direction(draft, job)
    b = expanded["scene"]["beats"][2]
    assert b["painted_text"] == ["Gravity"] and b["graphic_ids"] == ["path"]
    assert expanded["design"]["graphics"][-1]["destination_id"] == "part2"
    assert not compact._duplicate_label(g, art["texts"], {"word"})
    g["description"] = "Text label Gravity with a curved arrow"
    assert not compact._duplicate_label(g, art["texts"], set())


def test_cue_shortening_is_exact_localized_and_never_moves_a_repeated_start():
    phrase = "First take the stone from the far ledge"
    assert (
        compact._cue(phrase, "First take the stone from here. " + phrase)
        == "First take the stone from the"
    )
    assert (
        compact._cue("पहले हम दो चीजों को साथ में रखते हैं", "पहले हम दो चीजों को साथ में रखते हैं।")
        == "पहले हम दो"
    )
    assert compact._cue(phrase, "Unrelated words.") == phrase


def test_a_closeup_can_name_its_mechanism_but_layout_alone_is_insufficient():
    from chalk.voiceover import _script_issue

    job = dict(
        topic="How do neurons communicate?",
        lesson_plan=dict(
            title="A chemical bridge",
            lesson_arc=dict(
                running_example="Two multipolar neurons connected by a chemical synapse",
                aha_sentence="Chemicals bridge the gap where electricity cannot.",
            ),
        ),
        scene_plan=dict(
            title="Binding changes the receiver",
            micro_idea="Binding alters ion flow without guaranteed firing.",
            visual_topology="Close view of yellow receptors. Channel opens. Voltage trace appears.",
        ),
    )
    speech = (
        "Matching proteins called receptors catch the messengers. This contact opens tiny "
        "channels, letting charged particles flow into the cell. This changes the voltage "
        "and makes it more likely to send its own electrical pulse."
    )
    assert _script_issue([job], {"s03": [speech]}, "en-IN") is None
    unrelated = (
        "Warm streams of vapor flow up from the ground and cool high above the ocean. "
        "The close view changes as a yellow line appears through a white cloud. "
        "Tiny droplets become heavy enough to fall as rain."
    )
    assert _script_issue([job], {"s03": [unrelated]}, "en-IN")
    job["scene_plan"]["visual_topology"] = "A small yellow arrow above a white line."
    assert _script_issue([job], {"s03": [speech]}, "en-IN")


def test_restore_one_unambiguous_article_without_guessing_a_turned_claim():
    cue = "contact creates friction"
    assert (
        compact._cue(cue, "This contact creates the friction that slows the wheel.")
        == "contact creates the friction"
    )
    assert compact._cue(cue, "This contact creates no friction.") == cue
    assert compact._cue(cue, "Contact creates the friction. Contact creates the friction.") == cue
    assert compact._cue("moves five steps", "It moves six steps.") == "moves five steps"


def test_checklist_preserves_every_row_and_replays_the_previous_grouping():
    job, draft = _sample()
    checks = [f"Check item {i} on the diagram." for i in range(12)]
    draft["design"]["acceptance_checks"] = checks
    result = inkling.expand_direction(deepcopy(draft), job)
    assert result["design"]["acceptance_checks"] == checks
    planning.SceneDirection.model_validate(result)
    result = inkling.expand_direction(draft, job, legacy_limits=True)
    rows = result["design"]["acceptance_checks"]
    assert len(rows) == 8
    assert " ".join(rows) == " ".join(checks)
    planning.SceneDirection.model_validate(result)


def test_detailed_board_preserves_full_instructions_without_padding_the_artist_wire(tmp_path):
    job, draft = _sample()
    art = draft["design"]
    stone = art["graphics"][0]
    stone["description"] = "A small round stone on a ledge. " * 155 + "A chip in its rim."
    stone["internal_details"] = [f"Small facet {n}." for n in range(13)] + [
        "A continuous curved edge. " * 24 + "A darker notch."
    ]
    art["visual_hierarchy"] = (
        "comparison | " + "Use the same scale for both ledges. " * 26 + "The ledges line up."
    )
    checks = [f"Check {i}. " + "The same stone moves vertically. " * 65 for i in range(14)]
    art["acceptance_checks"] = checks
    expanded = inkling.expand_direction(draft, job)
    assert expanded["design"]["master_prompt"].endswith(
        "part2: The same stone falling beside the ledge."
    )
    _, wire = adapter.freeze_direction(job, expanded["scene"], expanded["design"], tmp_path)
    full_bytes = (tmp_path / "board_prompt.json").read_bytes()
    assert len(full_bytes) > 32_000
    full = json.loads(full_bytes)
    assert full["artist_checklist"][-len(checks) :] == checks
    assert full["elements"][0]["description"] == stone["description"]
    assert full["elements"][0]["internal_details"] == stone["internal_details"]
    assert "A chip in its rim" in wire and "A darker notch" in wire
    assert "The ledges line up" in wire and "Check 13" not in wire
    previous = deepcopy(full)
    previous["visual_style"]["illustration_version"] = 5
    assert "The ledges line up" not in prompts.compact_board(previous)["composition"]


def test_generated_title_echo_does_not_create_an_extra_spoken_cue():
    job, draft = _sample()
    labels = draft["design"]["labels"]
    title = job["scene_plan"]["title"]
    labels.append(dict(labels[0], id="recap", text=title))
    expanded = inkling.expand_direction(draft, job)
    assert [t["text"] for t in expanded["design"]["texts"]] == [title, "Gravity"]
    assert expanded["scene"]["beats"][-1]["painted_text"] == ["Gravity"]


def _scripted():
    job, draft = _sample()
    job["scene_plan"]["spoken_steps"] = [
        "A stone is resting on the high ledge.",
        "Its support disappears when it crosses the edge.",
        "Gravity keeps pulling that stone toward the ground.",
    ]
    del draft["scene"]["narration"]
    for moment in draft["scene"]["moments"].values():
        del moment["trigger"]
    return job, draft


def test_single_script_owns_speech_order_and_every_reveal():
    job, draft = _scripted()
    spec = prompts.sarvam_body("SceneDirection", job)["response_format"]["json_schema"]["schema"]
    fields = spec["properties"]["scene"]["properties"]
    assert "narration" not in fields
    assert set(fields["moments"]["properties"]["b1"]["properties"]) == {"reveal"}
    assert spec["properties"]["design"]["properties"]["graphics"]["items"]["properties"]["beat_id"][
        "enum"
    ] == ["b1", "b2", "b3"]
    value = inkling.expand_direction(deepcopy(draft), job)
    validated = planning.SceneDirection.model_validate(value)
    assert validated.scene.narration == " ".join(job["scene_plan"]["spoken_steps"])
    assert [b.phrase for b in validated.scene.beats] == ["A stone", "Its support", "Gravity keeps"]
    assert validated.scene.beats[-1].painted_text == ["Gravity"]
    # Preserve the shared plan even across independently corrected boards.
    assert "trigger" not in draft["scene"]["moments"]["b1"]
    assert compact.score(
        dict(job, validation_feedback="Differently cued a and b cross in the design.")
    )
    assert not compact.score(dict(job, validation_feedback="The speech is wrong."))


def test_drawing_turn_cannot_replace_approved_speech():
    job, draft = _scripted()
    draft["scene"]["narration"] = "A different story"
    with pytest.raises(ValueError, match="only the visual reveal"):
        inkling.expand_direction(draft, job)


@pytest.mark.parametrize("defect", ["short", "long", "duplicate", "handoff"])
def test_unsuitable_speech_is_not_bound_to_unrelated_visual_cues(defect):
    job, _ = _scripted()
    plan = job["scene_plan"]
    if defect == "short":
        plan["spoken_steps"] = ["One.", "Two.", "Three."]
    elif defect == "long":
        plan["spoken_steps"][-1] += " Surprise." * 22
    elif defect == "duplicate":
        plan["spoken_steps"][-1] = plan["spoken_steps"][0]
    else:
        plan["handoff_question"] = "What changed?"
    assert not compact.score(job)
    fields = prompts.sarvam_body("SceneDirection", job)["response_format"]["json_schema"]["schema"][
        "properties"
    ]["scene"]["properties"]
    assert "narration" in fields


def test_spoken_step_prefixes_keep_devanagari_graphemes():
    job, _ = _scripted()
    plan = job["scene_plan"]
    plan["target_words"] = 21
    plan["spoken_steps"] = [
        "ये पत्तियाँ सूरज की रोशनी लेती हैं।",
        "जड़ें मिट्टी से पानी खींचती हैं।",
        "पत्तियाँ इस ऊर्जा से भोजन बनाती हैं।",
    ]
    assert len(compact.score(job)) == 3
    assert [line for line, _ in compact.score(job)] == plan["spoken_steps"]
    assert all(line.startswith(cue) for line, cue in compact.score(job))


def test_fresh_direction_omits_unusable_script_without_changing_the_stored_plan():
    job, _ = _scripted()
    job["scene_plan"]["spoken_steps"][0] *= 10
    saved = deepcopy(job)
    fresh = compact.teaching_task(job)
    assert "spoken_steps" not in fresh["scene_plan"]
    assert fresh["scene_plan"]["target_words"] == 27
    assert fresh["scene_plan"]["micro_idea"] == job["scene_plan"]["micro_idea"]
    assert job == saved
    old, _ = _sample()
    assert compact.teaching_task(old) == old


def test_no_opaque_id_in_a_board_can_change_its_connections_or_visible_text():
    g = [dict(id="Rock 1"), dict(id="mark_1")]
    c = [dict(id="Arrow#1", source_id="Rock 1", destination_id="mark_1")]
    t = [dict(id="Label A", text="Rock 1", embedded_in="Rock 1")]
    compact._canonical_ids(g, t, c)
    assert g[0]["id"] == c[0]["source_id"] == t[0]["embedded_in"]
    assert g[1]["id"] == c[0]["destination_id"] == "mark_1"
    assert t[0]["text"] == "Rock 1"
    assert len({i["id"] for i in g + t + c}) == 4
    duplicate = [dict(id="Rock 1"), dict(id="Rock 1")]
    compact._canonical_ids(duplicate, [], [])
    assert duplicate == [dict(id="Rock 1"), dict(id="Rock 1")]


def test_entire_factual_checklist_survives_projection():
    job, draft = _scripted()
    checks = [f"Keep fact {i}." for i in range(11)]
    draft["scene"]["accuracy_constraints"] = checks
    result = inkling.expand_direction(draft, compact.teaching_task(job))
    scene = planning.SceneDirection.model_validate(result).scene
    assert scene.accuracy_constraints == checks


@pytest.mark.parametrize("closing_question", [True, False])
def test_bound_visual_inventory_covers_explanation_through_last_statement(closing_question):
    job, _ = _scripted()
    if closing_question:
        question = "What pulls the stone toward the ground?"
        job["scene_plan"]["spoken_steps"][-1] = question
        job["scene_plan"]["handoff_question"] = question
    task = compact.teaching_task(job)
    body = prompts.sarvam_body("SceneDirection", task)
    wire = json.loads(body["messages"][-1]["content"])["task"]
    assert wire["scene_plan"] == job["scene_plan"]
    ids = "(b1, b2)" if closing_question else "(b1, b2, b3)"
    assert ids in wire["cue_contract"]
    assert "design arrays" in wire["cue_contract"]
    assert "lettering only in labels" in wire["cue_contract"]


def test_rebuild_both_versions_of_the_frozen_cue_contract(tmp_path):
    job, _ = _scripted()
    job["lesson_plan"]["outline"] = [job["scene_plan"]]
    turn = _Turn(job, "high")
    original = dict(job, validation_feedback="")
    del original["target_word_count"]
    for prior in (True, False):
        expected = compact.teaching_task(original, previous=prior)
        request = prompts.sarvam_body("SceneDirection", expected)
        saved = tmp_path / "request.json"
        saved.write_text(json.dumps(request), encoding="utf8")
        stage, prepared = turn.prepare(recorded=saved)
        assert stage == "SceneDirection"
        assert prepared == expected
        assert prompts.sarvam_body(stage, prepared) == request
