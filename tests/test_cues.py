"""Regression tests for pixel ownership and sample-clock cue placement."""

import numpy as np
import pytest
from PIL import Image, ImageDraw

from chalk import regions
from chalk.cues import frame, schedule
from chalk.grounding import apply_review, local_assignment, word_anchors
from chalk.render import _mask_owners
from chalk.run import RunError


def _part(name, box, pixels, rgb):
    return dict(id=name, box=box, pixels=pixels, rgb=rgb, kind="graphic")


def test_delayed_interior_keeps_outline_and_never_shows_future_ink(monkeypatch):
    monkeypatch.setattr(regions, "locate_text", lambda *args: [])
    image = Image.new("RGBA", (300, 200), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    pen.rectangle((20, 20, 250, 165), outline="black", width=4, fill=(188, 220, 248))
    pen.ellipse((120, 70, 155, 105), fill=(220, 50, 20))
    board = regions.measure(image, dict(heading={"text": ""}, cues=[]))
    assert image.getpixel((0, 0)) == (0, 0, 0, 0)
    assert board.pixels[0, 0].tolist() == [255] * 3
    detail, body = board.parts
    assert board.owner.min() == 1 and board.owner.max() == 2
    assert board.owner[85, 136] == 1 and board.owner[28, 45] == 2
    events = [dict(region_id="outline"), dict(region_id="detail")]
    members = {"outline": [body["id"]], "detail": [detail["id"]]}
    owners, fills = _mask_owners(board, events, members)
    assert fills == {body["id"]: "detail"}
    assert owners[20, 35] == 1
    assert owners[28, 45] == owners[85, 136] == 2
    assert board.owner[28, 45] == 2


def test_connected_fiber_has_two_cuts_but_single_rectangle_has_none():
    mask = np.zeros((100, 400), bool)
    mask[:, :115] = True
    mask[43:50, :] = True
    mask[25:75, 330:] = True
    assert regions._bridges(mask) == [115, 330]
    assert regions._bridges(np.ones_like(mask)) == []


def test_heading_rejects_overlapping_painted_diagram():
    rgb = np.full((100, 400, 3), 255, np.uint8)
    title = np.zeros(rgb.shape[:2], bool)
    title[20:30, 10:65] = True
    rgb[title] = 0
    rgb[25, 200] = [0, 100, 200]
    with pytest.raises(RunError, match="cover a drawing"):
        regions._move_heading(rgb, title)
    assert rgb[25, 200].tolist() == [0, 100, 200]


def test_insets_cannot_float_ahead_of_their_host():
    parts = [
        _part("rim", [110, 140, 450, 550], 51000, [246, 214, 179]),
        _part("port", [111, 253, 148, 287], 940, [21, 129, 66]),
        _part("shade", [315, 257, 342, 298], 830, [253, 207, 168]),
    ]
    beats = [
        dict(id="a", drawing="A green dot", position="left", phrase="Locate the green port."),
        dict(id="b", drawing="Large orange body", position="left", phrase="See its orange body."),
    ]
    result = local_assignment(parts, {"beats": beats}, {"port": "green"}, (1000, 600))
    assert result == {"rim": "a", "port": "a", "shade": "a"}


def test_word_anchor_is_in_its_own_beat_and_cuts_never_accumulate_drift():
    parts = [
        _part("base", [0, 0, 100, 110], 10000, [122, 122, 122]),
        _part("g", [190, 150, 199, 160], 80, [0, 150, 149]),
        dict(id="label", kind="text", box=[100, 110, 150, 120], start_sample=24001),
    ]
    board = regions.Board(np.zeros((200, 200, 3), np.uint8), np.ones((200, 200), int), parts, 0)
    track = dict(
        duration_samples=64961,
        cues=[
            dict(beat_id="first", start_sample=0, end_sample=9000),
            dict(beat_id="second", start_sample=9600, end_sample=64500),
        ],
        words=[
            dict(text="Drops", start_sample=2000),
            dict(text="Watch", start_sample=9600),
            dict(text="drops,", start_sample=24001),
        ],
    )
    assignment = {"base": "first", "g": "second"}
    anchors = word_anchors(parts[:2], assignment, track, {"drop": "teal"})
    assert anchors == {"g": "drops"}
    count, events, members = schedule(board, track, 481, assignment, anchors)
    assert frame(481) + count == frame(64961 + 481)
    instant, base, dot = events
    assert members[dot["region_id"]] == ["g"]
    assert (
        instant["start_frame"]
        == instant["end_frame"]
        == dot["start_frame"]
        == frame(481 + 24001) - 1
    )
    assert base["end_frame"] < dot["start_frame"] < dot["end_frame"] < count
    with pytest.raises(RunError, match="belong to its spoken phrase"):
        schedule(board, track, 481, assignment, {"base": "watch"})


@pytest.mark.parametrize(
    "bad",
    [
        {"assignment": {}},
        {"assignment": {"p": "later"}},
        {"anchors": {"z": "x"}},
        {"anchors": {"p": ""}},
    ],
)
def test_invalid_review_never_invents_a_new_region_or_word(bad):
    reviewed = dict(signature="ok", assignment={"p": "start"}) | bad
    with pytest.raises(RunError):
        apply_review({"p": "start"}, reviewed, "ok", {"start"})
