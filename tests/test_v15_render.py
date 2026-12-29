"""Saaras and the approved joint scene drive the same timeline on replay."""

import json

import cv2
import numpy as np
import pytest

from chalk.animation.production import aligned_scene, prepare
from chalk.cues import scene_map
from chalk.languages import DEFAULT_VOICE
from chalk.paid import digest
from chalk.run import RunError, _encode
from chalk.storyboard.core import PlanError
from tests.test_v15_ownership import _dot, _measured


def _speech(lines):
    spoken = dict(id="s01", lead_in=0.2, tail_hold=0.8, narration=[])
    track = dict(sample_rate=24000, duration_samples=16 * 960 * 6, words=[], cues=[])
    for i, text in enumerate(lines):
        spoken["narration"].append(dict(id=f"u{i + 1:02}", text=text, pause_after=0.0, speed=1.0))
        start = 4800 + i * 24000
        for j, token in enumerate(text.split()):
            word = start + j * 4800
            track["words"].append(
                dict(text=token, start_sample=word, end_sample=word + 3600, source="saaras")
            )
        track["cues"].append(
            dict(
                beat_id=f"b{i + 1}",
                start_sample=start,
                end_sample=track["words"][-1]["end_sample"],
                phrase=text,
            )
        )
    return spoken, track


@pytest.mark.parametrize(
    "lines",
    [
        ["Light speeds up.", "Look at the dot."],
        ["प्रकाश तेज होता है।", "नीले बिंदु को देखो।"],
        ["ஒளி வேகமாக செல்கிறது.", "நீல புள்ளியைப் பாருங்கள்."],
    ],
)
def test_known_words_partition_at_their_real_measured_boundaries(lines):
    spoken, track = _speech(lines)
    track["words"][1]["source"] = "interpolated"
    measured = aligned_scene(spoken, track)
    first, last = measured["utterances"]
    assert first["start"] == 0.2 and last["start"] == 1.2
    assert first["text"] == lines[0] and last["text"] == lines[1]
    assert first["words"][1]["confidence"] == 0
    assert " ".join(w["word"] for w in last["words"]) == lines[1]


@pytest.mark.parametrize(
    "defect", ["earlier", "later", "short", "extra", "alien", "wrong_clock", "extra_regions"]
)
def test_alien_or_unmeasured_speech_never_drives_the_drawings(defect):
    spoken, track = _speech(["The neuron fires.", "Signals travel fast."])
    if defect == "earlier":
        track["words"][1]["start_sample"] = 4800
    elif defect == "later":
        track["words"][-1]["end_sample"] = track["duration_samples"]
    elif defect == "short":
        track["words"].pop()
    elif defect == "extra":
        track["words"].append(dict(track["words"][-1]))
    elif defect == "extra_regions":
        spoken["regions"] = []
    elif defect == "wrong_clock":
        track["duration_samples"] -= 1
    else:
        track["words"][1]["text"] = "towel"
    with pytest.raises(PlanError):
        aligned_scene(spoken, track)


def test_joint_board_reveals_on_exact_spoken_words_and_drives_ask_chalk(tmp_path):
    board, png = _dot(tmp_path)
    (tmp_path / "image").mkdir()
    png.rename(tmp_path / "image/board.png")
    lines = ["First look up.", "See the blue dot."]
    spoken, track = _speech(lines)
    script = " ".join(lines)
    board["scene"].update(
        pipeline_version=17,
        title="DOT",
        learning_goal="Spot the blue dot.",
        narration=script,
        accuracy_constraints=["Exactly one dot."],
        beats=[
            dict(id="b1", phrase="look up", graphic_ids=[]),
            dict(id="b2", phrase="blue dot", graphic_ids=["dot"]),
        ],
    )
    board["design"]["texts"][0]["beat_id"] = "b1"
    board["design"]["graphics"][0]["beat_id"] = "b2"
    (tmp_path / "board.json").write_bytes(_encode(board))
    (tmp_path / "spoken.json").write_bytes(_encode(spoken))
    sha = {n: digest((tmp_path / n).read_bytes()) for n in ("image/board.png", "board.json")}
    measured = dict(
        source_sha256=sha["image/board.png"],
        board_sha256=sha["board.json"],
        annotation=_measured(board),
    )
    (tmp_path / "selectors.json").write_bytes(_encode(measured))
    director = dict(script=script)
    scene = dict(id="s01", start_sample=0, sha256=sha)

    def run(name, review=None):
        return prepare(
            tmp_path,
            scene,
            director,
            track,
            tmp_path / name,
            tmp_path / "cache",
            review,
            DEFAULT_VOICE,
        )

    renderer, summary, selection, _, size = run("original")
    assert summary["engine_version"] == "animator-v17.5"
    assert summary["checks"]["final_frame_equals_resized_source"]
    assert summary["timeline_review"]["pass"]
    assert not summary["unlocated_words"]
    assert not summary["alignment_warnings"]
    assert np.all(renderer.timing[renderer.masks["title"]] == 10)
    dot = renderer.timing[renderer.masks["dot"]]
    assert np.unique(dot).size > 3
    assert summary["events"][1]["start_frame"] == 40
    assert dot.min() >= 40
    assert np.all(renderer.render_rgb(39)[renderer.masks["dot"]] == 255)
    tutor = scene_map(scene, track, summary, size, {"language": "en-IN"})
    heading, graphic = tutor["regions"]
    assert heading["atMs"] == 400 and heading["text"] == "DOT"
    assert graphic["atMs"] == summary["events"][1]["end_frame"] * 40
    assert graphic["cue"] == 1
    again = run("replay", json.loads(_encode(selection)))
    assert again[1]["checks"] == summary["checks"]
    with pytest.raises(RunError, match="Review does not match"):
        run("invalid", dict(selection, signature="changed"))
    measured["source_sha256"] = "another"
    (tmp_path / "selectors.json").write_bytes(_encode(measured))
    with pytest.raises(PlanError, match="different scene"):
        run("swapped")


def test_recovered_label_and_fill_share_the_spoken_beat_in_production(tmp_path):
    board, png = _dot(tmp_path)
    image = cv2.imread(str(png))
    cv2.circle(image, (768, 432), 100, (240, 220, 150), -1)
    cv2.circle(image, (768, 432), 100, (0, 0, 0), 6)
    cv2.putText(image, "GO", (728, 450), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (0, 0, 0), 5)
    (tmp_path / "image").mkdir()
    assert cv2.imwrite(str(tmp_path / "image/board.png"), image)

    lines = ["Watch the dot.", "Now it says go."]
    spoken, track = _speech(lines)
    script = " ".join(lines)
    board["scene"].update(
        pipeline_version=17,
        title="DOT",
        learning_goal="Read the signal.",
        narration=script,
        accuracy_constraints=["One dot."],
        beats=[
            dict(id="b1", phrase="Watch", graphic_ids=["dot"]),
            dict(id="b2", phrase="Now", graphic_ids=[]),
        ],
    )
    board["design"]["graphics"][0]["beat_id"] = "b1"
    board["design"]["texts"][0]["beat_id"] = "title"
    bounds = dict(x=470, y=460, width=60, height=80)
    board["design"]["texts"].append(
        dict(
            id="label",
            beat_id="b2",
            text="GO",
            relative_size="label",
            embedded_in="",
            bounds=bounds,
        )
    )
    annotation = _measured(board, notes=["ARTWORK: label embedded inside dot"])
    annotation["regions"].append(
        dict(
            id="label",
            kind="text",
            boxes=[bounds],
            polygons=[],
            pixel_mode="dark",
            observed_text="GO",
            description="Painted lettering",
        )
    )
    (tmp_path / "board.json").write_bytes(_encode(board))
    (tmp_path / "spoken.json").write_bytes(_encode(spoken))
    sha = {n: digest((tmp_path / n).read_bytes()) for n in ("image/board.png", "board.json")}
    selectors = dict(
        source_sha256=sha["image/board.png"], board_sha256=sha["board.json"], annotation=annotation
    )
    (tmp_path / "selectors.json").write_bytes(_encode(selectors))
    renderer, summary, selection, _, _ = prepare(
        tmp_path,
        dict(id="s01", start_sample=0, sha256=sha),
        dict(script=script),
        track,
        tmp_path / "render",
        tmp_path / "cache",
        None,
        DEFAULT_VOICE,
    )
    events = {event["region_id"]: event for event in summary["events"]}
    (face,) = [rid for rid, beat in selection["assignment"].items() if beat == "b2"]
    # "Now" starts at frame 30. "Go" comes 15 frames later on the same beat.
    assert events[face]["start_frame"] == events["label"]["start_frame"] == 30
    assert np.all(renderer.timing[renderer.masks["label"]] == 30)


def test_adjacent_arrow_and_endpoint_share_the_same_rounded_frame():
    from chalk.animation.production import _quantize_joins

    unit = dict(
        id="u01",
        text="Left and right",
        words=[
            dict(word="Left", start=0.32, end=0.47, confidence=1.0),
            dict(word="and", start=0.49, end=0.55, confidence=1.0),
            dict(word="right", start=0.58, end=0.8, confidence=1.0),
        ],
    )
    anchor = dict(phrase=unit["text"], utterance_id="u01")
    first = dict(
        id="right",
        action="reveal",
        anchor=anchor,
        offset_seconds=0.7012,
        duration=0.70119,
        depends_on=[],
    )
    link = dict(
        id="link",
        action="reveal",
        anchor=anchor,
        offset_seconds=1.4024,
        duration=0.3,
        depends_on=["right"],
    )
    assert round((0.32 + first["offset_seconds"]) * 25) + round(first["duration"] * 25) == 44
    _quantize_joins({"cues": [first, link]}, {"utterances": [unit]})
    assert round((0.32 + first["offset_seconds"]) * 25) + round(first["duration"] * 25) == 43
    assert round((0.32 + link["offset_seconds"]) * 25) == 43
    first["duration"] = 0.74
    _quantize_joins({"cues": [first, link]}, {"utterances": [unit]})
    assert first["duration"] == 0.74


def test_padded_clock_respects_measured_voice_tail():
    spoken, track = _speech(["Watch.", "The signal arrives."])
    track["voice_samples"] = 48000
    aligned = aligned_scene(spoken, track)
    assert aligned["utterances"][-1]["end"] == 2.2
    assert aligned["duration"] == 3.84
    track["voice_samples"] = 24000
    with pytest.raises(PlanError, match="speech interval"):
        aligned_scene(spoken, track)
