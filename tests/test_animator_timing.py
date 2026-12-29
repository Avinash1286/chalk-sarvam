"""Animator V17 pacing snapshots and sheet-free evidence checks."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from chalk.animation import timing
from chalk.animation.image_scene import ImageSceneRenderer
from chalk.animation.timeline_review import verify_timeline
from chalk.storyboard.core import PlanError


def test_diagram_uses_the_explanation_without_moving_the_next_word_or_label():
    scene = dict(
        id="s01",
        title="Cross section",
        learning_goal="See the valves.",
        accuracy_constraints=[],
        narration="The pump has two valves. Water enters.",
        pipeline_version=17,
        beats=[
            dict(id="b1", phrase="The pump", graphic_ids=["pump"]),
            dict(id="b2", phrase="Water enters", graphic_ids=["water"]),
        ],
    )
    design = dict(
        graphics=[
            dict(id="pump", beat_id="b1", kind="illustration", bounds=dict(width=630, height=350)),
            dict(id="water", beat_id="b2", kind="illustration", bounds=dict(width=90, height=30)),
        ],
        texts=[dict(id="name", beat_id="b1")],
    )
    regions = [
        dict(id="pump", kind="graphic"),
        dict(id="name", kind="text"),
        dict(id="water", kind="graphic"),
    ]
    speech = dict(
        duration=9,
        words=[
            dict(word=word, start=t, end=t + 0.35)
            for word, t in zip(scene["narration"].split(), [0, 0.3, 1.5, 3, 5.1, 7, 8], strict=True)
        ],
    )

    def cues(enabled):
        return timing.director_scene(
            scene, design, Path("pump.png"), regions, speech, fps=25, diagram_pacing=enabled
        )["cues"]

    frozen = cues(False)
    paced = cues(True)
    assert frozen[1:] == paced[1:]
    assert paced[1]["duration"] == 0
    assert frozen[0]["anchor"] == paced[0]["anchor"]
    assert frozen[0]["duration"] == 2.8
    assert paced[0]["duration"] == pytest.approx(5.45)
    scene["hold_beat_id"] = "b1"
    assert cues(True) == cues(False)


def _schedule(gap, *, point_onset=False, confidence=0.95):
    scene = dict(
        id="s01",
        title="Track the change",
        learning_goal="Compare the two piles.",
        accuracy_constraints=[],
        narration="Left and right piles. Shift one. Both are even.",
        pipeline_version=17,
        hold_beat_id="b2",
        beats=[
            dict(id="b1", phrase="Left and right", graphic_ids=["link", "left", "right"]),
            dict(id="b2", phrase="Shift one", graphic_ids=["change"]),
            dict(id="b3", phrase="Both are even", graphic_ids=["result"]),
        ],
    )
    design = dict(
        graphics=[
            dict(id="left", beat_id="b1", kind="illustration"),
            dict(id="right", beat_id="b1", kind="illustration"),
            dict(id="link", beat_id="b1", kind="arrow", source_id="left", destination_id="right"),
            dict(id="change", beat_id="b2", kind="illustration"),
            dict(id="result", beat_id="b3", kind="illustration"),
        ],
        texts=[
            dict(id="heading", beat_id="title"),
            dict(id="label", beat_id="b1"),
            dict(id="token", beat_id="b1", embedded_in="right"),
            dict(id="answer", beat_id="b3"),
        ],
    )
    regions = [
        dict(id=name, kind=kind, box=dict(x=x, y=y, width=80, height=60))
        for name, kind, x, y in [
            ("heading", "text", 440, 20),
            ("left", "graphic", 90, 300),
            ("right", "graphic", 830, 300),
            ("link", "graphic", 450, 300),
            ("label", "text", 830, 370),
            ("token", "text", 60, 500),
            ("change", "graphic", 470, 610),
            ("result", "graphic", 140, 810),
            ("answer", "text", 280, 810),
        ]
    ]
    starts = [0.32, 0.53, 0.76, 1.12, 5.11 + gap, 5.45 + gap, 8.45 + gap, 8.82 + gap, 9.12 + gap]
    words = [
        dict(word=w, start=t, end=t + 0.19, confidence=0.95)
        for w, t in zip(scene["narration"].split(), starts, strict=True)
    ]
    if point_onset:
        words[4].update(end=words[4]["start"], confidence=confidence)
    utterance = dict(id="u01", text=scene["narration"], pause_after=0, speed=1)
    aligned = dict(
        id="s01",
        frame_count=304,
        start_sample=0,
        utterances=[dict(utterance, words=words, end=10.42 + gap)],
    )
    spoken = dict(id="s01", narration=[utterance], lead_in=0.2, tail_hold=0.8)
    authored = timing.timed_scene(
        scene, design, Path("board.png"), regions, spoken, aligned, fps=25
    )
    plan = dict(fps=25, scenes=[authored])
    data = dict(sample_rate=24000, method="known-transcript", scenes=[aligned])
    events = timing.compile_timeline(plan, data)["scenes"][0]["events"]
    return {e["region_id"]: (e["start_frame"], e["end_frame"]) for e in events}


@pytest.mark.parametrize(
    "gap, frames",
    [
        (-0.50, (42, 76, 92, 115, 136, 199, 228)),
        (0, (45, 82, 100, 128, 149, 211, 240)),
        (0.50, (49, 90, 110, 140, 161, 224, 253)),
    ],
)
def test_original_stagger_label_and_hold_frames(gap, frames):
    """Expected frames measured with the active Animator director and compiler."""
    right, link, link_end, change, hold, result, end = frames
    assert _schedule(gap) == {
        "heading": (0, 0),
        "left": (8, right),
        "right": (right, link),
        "label": (right, right),
        "token": (right, right),
        "link": (link, link_end),
        "change": (change, hold),
        "result": (result, end),
        "answer": (result, result),
    }


def test_measured_point_onset_keeps_the_same_frame_and_confidence_gate():
    from chalk.animation.timing import WeakAlignment

    assert _schedule(0, point_onset=True) == _schedule(0)
    with pytest.raises(WeakAlignment, match="weak acoustic alignment"):
        _schedule(0, point_onset=True, confidence=0.04)


def test_an_early_label_cannot_conceal_a_late_drawing():
    scene = dict(
        narration="Rain begins",
        pipeline_version=17,
        beats=[
            dict(id="b1", phrase="Rain", graphic_ids=[]),
            dict(id="b2", phrase="begins", graphic_ids=["g"]),
        ],
    )
    design = dict(texts=[dict(id="label", beat_id="b1")], graphics=[dict(id="g", beat_id="b2")])
    measured = dict(
        words=[dict(word="Rain", start=0.12, end=0.45), dict(word="begins", start=2.51, end=2.86)]
    )
    with pytest.raises(PlanError, match="first graphic begins too late"):
        timing.director_scene(scene, design, Path("board.png"), [], measured, fps=25)


def test_sheet_free_review_preserves_frame_evidence_and_detects_drift(tmp_path, monkeypatch):
    board = np.full((180, 320, 3), 255, np.uint8)
    board[65:120, 150:215] = (10, 110, 130)
    Image.fromarray(board).save(tmp_path / "test.png")
    region = dict(id="square", kind="graphic", box=dict(x=0, y=0, width=1000, height=1000))
    events = [dict(region_id="square", start_frame=3, end_frame=15, action="reveal")]
    scene = dict(id="s01", image="test.png", regions=[region], events=events, frame_count=32)
    compiled = dict(size=[320, 180], fps=25, scenes=[scene])
    renderer = ImageSceneRenderer(scene, events, 320, 180, 25, tmp_path, seed=7)
    diagnostic = verify_timeline(compiled, tmp_path, renderer_instance=renderer)
    production = verify_timeline(
        compiled, tmp_path, renderer_instance=renderer, write_contact_sheets=False
    )
    assert diagnostic["scenes"][0].pop("contact_sheets")
    assert production["scenes"][0].pop("contact_sheets") == []
    assert production == diagnostic

    render = renderer.render_rgb

    def broken(n):
        frame = render(n)
        if n == 3:
            frame[0, 0] = 0
        return frame

    monkeypatch.setattr(renderer, "render_rgb", broken)
    with pytest.raises(PlanError, match="Sampled RGB frame"):
        verify_timeline(compiled, tmp_path, renderer_instance=renderer, write_contact_sheets=False)


@pytest.mark.parametrize(
    ("text", "protected", "is_endpoint", "confidence", "expected"),
    [
        ("carbon dioxide", False, False, 1, 2.0),
        ("CO₂", False, False, 1, 2.0),
        ("CO₂", False, False, 0, 0.35),
        ("carbon dioxide", True, False, 1, 0.35),
        ("carbon dioxide", False, True, 1, 0.35),
        ("water", False, False, 1, 0.35),
        ("carbon monoxide", False, False, 1, 0.35),
    ],
)
def test_labels_use_the_measured_name_only_inside_their_own_beat(
    text, protected, is_endpoint, confidence, expected
):
    speech = "Leaves take in carbon dioxide. Water enters too."
    words = [
        dict(word=w, start=t, end=t + 0.2, confidence=confidence)
        for w, t in zip(speech.split(), (0, 0.5, 1, 2, 2.4, 3, 3.4, 4), strict=True)
    ]
    scene = dict(
        narration=speech,
        beats=[dict(id="b1", phrase="Leaves take"), dict(id="b2", phrase="Water enters")],
    )
    design = dict(texts=[dict(id="label", text=text, beat_id="b1")])
    cues = [
        dict(id="cue_label", region_id="label", offset_seconds=0.35, depends_on=[]),
        dict(
            id="cue_g",
            region_id="g",
            offset_seconds=0.75,
            depends_on=["cue_label"] if is_endpoint else [],
        ),
    ]
    timing._spoken_labels(scene, design, cues, words, {"label"} if protected else set(), 25)
    assert [c["offset_seconds"] for c in cues] == [expected, 0.75]
