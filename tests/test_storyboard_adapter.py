"""The reviewed scene is the only source of speech, cues and paint."""

import json
from copy import deepcopy
from hashlib import sha256

import pytest

from chalk.alignment import SAMPLE_RATE, align
from chalk.run import RunError
from chalk.storyboard import adapter, inkling, planning, projection
from chalk.storyboard.core import PlanError, utterances
from tests.storyboard_fixtures import direction


def _lesson(
    first="Look, this blue neuron sends a short pulse down its long branch.",
    second="The second cell receives a chemical signal across the gap.",
    anchors=("blue neuron", "second cell"),
    title="THE GAP",
    caption="Signal",
    code="en-IN",
):
    plan = dict(
        id="s01",
        title=title,
        micro_idea="The signal must cross a tiny gap.",
        visual_topology="Blue neuron at left, peach neuron at right, separated by a small gap.",
        handoff_question="",
        claims_risk="low",
    )
    job = dict(
        language=code,
        topic="How do neurons communicate?",
        lesson_plan=dict(
            visual_conventions=["Blue sending cell, peach receiver."],
            heading_placement={"alignment": "center"},
        ),
        scene_plan=plan,
        quality_contract={"teaching": {"explanation": plan["micro_idea"]}},
        target_seconds=60,
        target_word_count=132,
    )
    response = direction(
        plan,
        [first, second],
        [
            ("Blue neuron with a long axon.", "#88BBFF", [90, 250, 370, 240]),
            ("Peach dendrite with receptor.", "#FF9966", [540, 250, 360, 240]),
        ],
        caption=caption,
    )
    for beat, phrase in zip(response["scene"]["beats"], anchors, strict=True):
        beat["phrase"] = phrase
    expanded = inkling.expand_direction(response, job)
    return job, expanded["scene"], expanded["design"]


def _timed(director):
    script = director["script"]
    words = script.split()
    observations = [dict(text=w, start=i, end=i + 0.5) for i, w in enumerate(words)]
    track = align(
        script,
        observations,
        len(words) * SAMPLE_RATE,
        [b["phrase"] for b in director["beats"]],
    )
    track["heading"] = {**director["heading"], "start_sample": 0}
    adapter.apply_anchors(director, track)
    return track


def test_single_direction_emits_artist_bytes_and_spoken_units(tmp_path):
    job, scene, design = _lesson()
    before = deepcopy((job, scene, design))
    director, prompt = adapter.freeze_direction(
        job, scene, design, tmp_path, quality="medium", rate=0.5
    )
    board = json.loads((tmp_path / "board.json").read_bytes())
    spoken = json.loads((tmp_path / "spoken.json").read_bytes())
    full = json.loads((tmp_path / "board_prompt.json").read_bytes())
    assert (job, scene, design) == before
    assert board["scene"]["pipeline_version"] == 17
    assert board["scene"]["detailed_image_direction"] is True
    assert board["scene"]["narration"] == director["script"] == scene["narration"]
    assert director == json.loads((tmp_path / "director.json").read_bytes())
    assert director["script"] == " ".join(b["phrase"] for b in director["beats"])
    assert spoken["narration"] == utterances(scene, max_words=12)
    assert director["script"] == " ".join(u["text"] for u in spoken["narration"])
    assert full == planning.image_request(board["design"], board["scene"], "1536x864", "medium")
    assert full["exact_text_inventory"]["strings"] == ["THE GAP", "Signal"]
    assert prompt.encode() == (tmp_path / "prompt.json").read_bytes()
    assert prompt.encode() == projection.prompt_bytes(projection.compact_board(full))
    assert director["script"] not in prompt and job["topic"] not in prompt
    assert set(json.loads(prompt)) == {"composition"}
    track = _timed(director)
    assert track["cues"][0]["start_sample"] == 0
    assert track["cues"][0]["anchor_sample"] == 2 * SAMPLE_RATE
    assert track["cues"][1]["anchor_sample"] == 13 * SAMPLE_RATE
    assert track["heading"]["start_sample"] == 0


@pytest.mark.parametrize(
    ("first", "second", "anchors", "title", "caption", "code"),
    [
        (
            "नीली कोशिका संकेत भेजती है।",
            "दूसरी कोशिका उस संकेत को ग्रहण करती है।",
            ("नीली कोशिका", "दूसरी कोशिका"),
            "संकेत कैसे जाता है",
            "संकेत",
            "hi-IN",
        ),
        (
            "নীল কোষ সংকেত পাঠায়।",
            "অন্য কোষ সেই সংকেত গ্রহণ করে।",
            ("নীল কোষ", "অন্য কোষ"),
            "কোষের সংকেত",
            "সংকেত",
            "bn-IN",
        ),
        (
            "நீல செல் சமிக்ஞையை அனுப்புகிறது.",
            "அடுத்த செல் அந்த சமிக்ஞையைப் பெறுகிறது.",
            ("நீல செல்", "அடுத்த செல்"),
            "செல் சமிக்ஞை",
            "சமிக்ஞை",
            "ta-IN",
        ),
    ],
)
def test_native_script_keeps_caps_and_spoken_heading(
    tmp_path, first, second, anchors, title, caption, code
):
    job, scene, design = _lesson(first, second, anchors, title, caption, code)
    scene["heading_beat_id"] = "b2"
    scene["beats"][1]["painted_text"].append(title)
    design["texts"][0]["beat_id"] = "b2"
    director, prompt = adapter.freeze_direction(job, scene, design, tmp_path)
    assert [b["phrase"] for b in director["beats"]] == [first, second]
    assert [b["anchor"] for b in director["beats"]] == list(anchors)
    assert [t["text"] for t in director["beats"][1]["labels"]] == [caption]
    assert title in prompt and caption in prompt
    track = _timed(director)
    assert track["heading"]["start_sample"] == track["cues"][1]["start_sample"]
    assert track["cues"][1]["start_sample"] == len(first.split()) * SAMPLE_RATE


def test_unrelated_speech_cannot_publish_private_assets(tmp_path):
    job, scene, design = _lesson()
    scene["narration"] = "Why does a wet towel dry faster in a breeze?"
    with pytest.raises(PlanError):
        adapter.freeze_direction(job, scene, design, tmp_path)
    assert not list(tmp_path.iterdir())


def test_replaying_a_frozen_board_detects_an_edited_script(tmp_path):
    args = _lesson()
    result = adapter.freeze_direction(*args, tmp_path)
    assert adapter.freeze_direction(*args, tmp_path) == result
    (tmp_path / "spoken.json").write_bytes(b"{}")
    with pytest.raises(RunError, match=r"spoken\.json"):
        adapter.freeze_direction(*args, tmp_path)
    assert (tmp_path / "spoken.json").read_bytes() == b"{}"


def test_padded_clock_tracks_lexical_cue_after_hyphen_and_pause(tmp_path):
    from chalk.assets import _timing

    args = _lesson(
        first="A star-shaped blue neuron sends a pulse — but the gap stops it.",
        second="Now the second cell receives the chemical signal.",
        anchors=("blue neuron", "second cell"),
    )
    director, _ = adapter.freeze_direction(*args, tmp_path)
    text = director["script"]
    words = [word for word in text.split() if word != "—"]
    observed = [dict(text=w, start=i, end=i + 0.5) for i, w in enumerate(words)]
    track = _timing(tmp_path, director, text, (len(words) * SAMPLE_RATE, observed))
    lead = SAMPLE_RATE // 5
    assert track["words"][0]["start_sample"] == lead
    assert track["cues"][0]["anchor_sample"] == lead + words.index("blue") * SAMPLE_RATE
    assert track["cues"][1]["anchor_sample"] == lead + words.index("second") * SAMPLE_RATE
    assert (
        track["cues"][1]["labels"][0]["start_sample"] == lead + words.index("signal.") * SAMPLE_RATE
    )


def _grouped_subject(opening="The amber transmitters", name="transmitters"):
    job, scene, design = _lesson(
        first=f"{opening} drift across the gap.",
        second="The receiving cell detects the chemical signal.",
        anchors=("drift across the gap", "receiving cell"),
    )
    main = scene["beats"][0]
    main["graphic_ids"].append(name)
    main["painted_text"] = ["TRANSMITTERS"]
    design["graphics"].insert(
        1,
        dict(
            design["graphics"][0],
            id=name,
            description="Amber transmitters are small, round particles.",
            fill_color="#F7C948",
            bounds=dict(x=472, y=350, width=64, height=80),
        ),
    )
    design["texts"].append(
        dict(
            design["texts"][1],
            id="subject",
            text="TRANSMITTERS",
            beat_id="b1",
            bounds=dict(x=410, y=530, width=180, height=50),
        )
    )
    return job, scene, design


def test_v7_paired_views_preserve_cast_shadows_and_landmarks(tmp_path):
    job, scene, design = _lesson()
    design["graphics"][0]["description"] = "A nearby ball and its cast shadow on a screen."
    design["graphics"][1]["description"] = "The same ball farther from the screen."
    _, prompt = adapter.freeze_direction(job, scene, design, tmp_path)
    assert "No decorative drop shadows" in prompt
    assert "projected silhouette" in prompt
    assert "shared landmarks and scale fixed" in prompt
    assert "specified distinct positions" in prompt
    assert "No shadows," not in prompt


def test_v8_separates_captions_without_inventing_rays(tmp_path):
    _, prompt = adapter.freeze_direction(*_lesson(), tmp_path)
    assert "own clear white space" in prompt
    assert "large and legible" in prompt
    assert "blocked rays" not in prompt
    assert "projected scale" not in prompt


def test_v8_only_routes_specified_shadow_rays(tmp_path):
    job, scene, design = _lesson()
    design["graphics"][0]["description"] = "A nearby ball and its cast shadow on a screen."
    design["graphics"][1]["description"] = "Blocked and grazing rays from a point source."
    _, prompt = adapter.freeze_direction(job, scene, design, tmp_path)
    assert "distinctive contours and gaps" in prompt
    assert "Stop blocked rays at first contact" in prompt
    assert "straight to the matching shadow edges" in prompt


def test_v7_paid_shadow_bytes_replay_unchanged(tmp_path, monkeypatch):
    job, scene, design = _lesson()
    design["graphics"][0]["description"] = "A nearby ball and its cast shadow on a screen."
    with monkeypatch.context() as patch:
        patch.setattr(adapter, "ILLUSTRATION_VERSION", 7)
        _, prior = adapter.freeze_direction(job, scene, design, tmp_path)
    _, replay = adapter.freeze_direction(job, scene, design, tmp_path)
    assert replay == prior
    assert sha256(replay.encode()).hexdigest() == (
        "06b2b261b7b52c1fbd04ce19354bc04e5a8383234b66e53d9039a22c361fd759"
    )


def test_v6_paid_artist_bytes_replay_unchanged(tmp_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(adapter, "ILLUSTRATION_VERSION", 6)
        _, prior = adapter.freeze_direction(*_lesson(), tmp_path)
    _, replay = adapter.freeze_direction(*_lesson(), tmp_path)
    assert replay == prior
    assert sha256(replay.encode()).hexdigest() == (
        "c11e840fe9882ff43be05175f156499b0bd016e842e02758c79433c0ce287c5a"
    )


def test_grouped_opening_draws_the_spoken_subject_on_its_name(tmp_path):
    from chalk.animation.timing import _beat_timing
    from chalk.assets import _timing

    args = _grouped_subject()
    original = deepcopy(args)
    director, prompt = adapter.freeze_direction(*args, tmp_path)
    board = json.loads((tmp_path / "board.json").read_bytes())
    scene = board["scene"]
    assert args == original
    assert scene["illustration_version"] == adapter.ILLUSTRATION_VERSION
    assert [b["graphic_ids"] for b in scene["beats"]] == [["transmitters"], ["part1"], ["part2"]]
    assert [b["phrase"] for b in scene["beats"]] == [
        "transmitters",
        "drift across the gap",
        "receiving cell",
    ]
    assert next(t for t in board["design"]["texts"] if t["id"] == "subject")["beat_id"] == "b0"
    assert director["script"] == args[1]["narration"]
    assert adapter.freeze_direction(*args, tmp_path) == (director, prompt)
    # Use a long spoken noun and a real pause before the action.
    starts = [0.013, 0.172, 0.615, 2.276] + [
        3 + i / 2 for i in range(len(director["script"].split()) - 4)
    ]
    observations = [
        dict(text=w, start=t, end=t + 0.10)
        for w, t in zip(director["script"].split(), starts, strict=True)
    ]
    observations[2]["end"] = 2.042
    track = _timing(tmp_path, director, director["script"], (10 * SAMPLE_RATE, observations))
    onset = round(0.815 * SAMPLE_RATE)
    assert (
        track["cues"][0]["anchor_sample"] == track["cues"][0]["labels"][0]["start_sample"] == onset
    )
    words = [
        {
            "word": w["text"],
            "start": w["start_sample"] / SAMPLE_RATE,
            "end": w["end_sample"] / SAMPLE_RATE,
        }
        for w in track["words"]
    ]
    timings = _beat_timing(scene, {"words": words})
    assert timings["b0"] == (0.815, 2.242)
    assert timings["b1"][0] == 2.476
    assert timings["b2"][0] == starts[8] + 0.2


@pytest.mark.parametrize(
    ("opening", "name"),
    [
        ("Imagine the amber transmitters", "transmitters"),
        ("The amber transmitters pause, then", "transmitters"),
        ("The amber transmitters", "new_state"),
        ("The yellow transmitters", "transmitters"),
        ("The transmitters, unlike earlier transmitters,", "transmitters"),
        ("Some particles", "transmitters"),
    ],
)
def test_ambiguous_or_later_action_stays_on_its_authored_cue(tmp_path, opening, name):
    args = _grouped_subject(opening, name)
    director, _ = adapter.freeze_direction(*args, tmp_path)
    assert [b["anchor"] for b in director["beats"]] == ["drift across the gap", "receiving cell"]


def test_unversioned_frozen_group_keeps_original_cues_and_prompt(tmp_path):
    from chalk.run import _encode

    job, raw, design = _grouped_subject()
    scene = planning.V15Scene.model_validate(raw).model_dump()
    scene.update(
        visual_conventions=job["lesson_plan"]["visual_conventions"],
        heading_layout="center",
        review_brief=job["topic"],
        source_review_version=17,
        pipeline_version=17,
        detailed_image_direction=True,
        quality_contract=job["quality_contract"],
    )
    approved = planning.auto_repair_design(design, scene)
    approved = planning.check_image_budget(approved, scene, "1536x864", "high", final_layout=True)
    previous = _encode(dict(scene=scene, design=approved)) + b"\n"
    path = tmp_path / "board.json"
    path.write_bytes(previous)
    director, prompt = adapter.freeze_direction(job, raw, design, tmp_path)
    assert len(director["beats"]) == 2
    assert path.read_bytes() == previous
    full = planning.image_request(approved, scene, "1536x864", "high")
    assert prompt.encode() == projection.prompt_bytes(projection.compact_board(full))


@pytest.mark.parametrize(
    "invalid",
    [
        b"bad",
        b"{}",
        b'{"scene":{"id":"s01"}}',
        b'{"scene":{"id":"s01","illustration_version":true}}',
        b'{"scene":{"id":"s01","illustration_version":4}}',
    ],
)
def test_invalid_board_cannot_switch_illustration_versions(tmp_path, invalid):
    path = tmp_path / "board.json"
    path.write_bytes(invalid)
    with pytest.raises(RunError):
        adapter.freeze_direction(*_grouped_subject(), tmp_path)
    assert list(tmp_path.iterdir()) == [path] and path.read_bytes() == invalid


def test_text_bearing_drawing_and_label_form_one_print_instruction(tmp_path):
    job, scene, design = _lesson(caption="बदलाव")
    card = design["graphics"][1]
    card["description"] = "A card with one horizontal line of text centered inside."
    adapter.freeze_direction(job, scene, design, tmp_path)
    full = json.loads((tmp_path / "board_prompt.json").read_bytes())
    before = deepcopy(full)
    composition = projection.compact_board(full)["composition"]
    assert full == before
    assert composition.count("बदलाव") == 1
    assert "The writing just described is exactly “बदलाव” once" in composition
    # An already submitted version still has the original detached inscription.
    before["visual_style"]["illustration_version"] = 4
    old = projection.compact_board(before)["composition"]
    assert "The writing just described" not in old and "बदलाव" in old


def test_schematic_rows_have_no_invented_handwriting_or_lost_shape(tmp_path):
    job, scene, design = _lesson()
    lines = design["graphics"][0]
    lines["description"] = (
        "Two short sentence lines stacked, each written as a line of handwriting. "
        "The upper line has a short gap. The lower line is continuous."
    )
    _, wire = adapter.freeze_direction(job, scene, design, tmp_path)
    text = json.loads(wire)["composition"]
    assert "Two short plain black strokes" in text
    assert "line of handwriting" not in text and "Leave these strokes unlettered" in text
    assert "upper line has a short gap" in text and "lower line is continuous" in text
    assert text.count("“Signal”") == 1


def test_artwork_lettering_cannot_capture_another_annotation():
    job, scene, design = _lesson()
    shape = design["graphics"][1]
    shape["description"] = "A white sign with the sentence written as 'No parking'."
    assert not projection.lettering_hosts(design["graphics"], design["texts"])
    shape["description"] = "A card with no lines of text."
    assert not projection.lettering_hosts(design["graphics"], design["texts"])
    shape["description"] = "A card containing one line of text."
    caption = design["texts"][-1]
    assert projection.lettering_hosts(design["graphics"], [caption]) == {caption["id"]: shape["id"]}
    assert not projection.lettering_hosts(design["graphics"], [caption, dict(caption, id="second")])
    assert not projection.lettering_hosts(
        design["graphics"], [dict(caption, embedded_in=shape["id"])]
    )
