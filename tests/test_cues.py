"""Regression tests for pixel ownership and sample-clock cue placement."""

import numpy as np
import pytest
from PIL import Image, ImageDraw

from chalk import regions, render
from chalk.cues import frame, schedule
from chalk.grounding import (
    _label_targets,
    align_stacked_labels,
    apply_review,
    local_assignment,
    word_anchors,
)
from chalk.render import _mask_owners
from chalk.run import RunError


def _part(name, box, pixels, rgb):
    return dict(id=name, box=box, pixels=pixels, rgb=rgb, kind="graphic")


def test_stacked_layout_preserves_spoken_cues_when_last_caption_is_leftmost():
    names = ["തുള്ളികൾ", "വലിയ തുള്ളികൾ", "മഴയായി"]
    positions = [
        "center right beside the pair",
        "lower right beside the drop",
        "lower left beside the arrow",
    ]
    boxes = [[320, 390, 440, 440], [550, 190, 680, 240], [560, 295, 740, 340]]
    labels = [
        dict(
            kind="text",
            text_source="layout",
            title=False,
            text=name,
            box=box,
            start_sample=i * 24000,
        )
        for i, (name, box) in enumerate(zip(names, boxes, strict=True))
    ]
    beats = [dict(labels=[dict(text=n, position=p)]) for n, p in zip(names, positions, strict=True)]
    align_stacked_labels(labels, beats, (1000, 600))
    assert [p["box"] for p in labels] == boxes
    assert [(p["text"], p["start_sample"]) for p in labels] == [
        (names[2], 48000),
        (names[0], 0),
        (names[1], 24000),
    ]


def test_ambiguous_and_overlapping_layouts_keep_original_cues():
    boxes = [[100, 400, 180, 435], [560, 175, 640, 226], [570, 304, 720, 342]]
    labels = [
        dict(text_source="layout", text=str(i), box=box, start_sample=i)
        for i, box in enumerate(boxes)
    ]
    planned = [
        dict(text=str(i), position=hint) for i, hint in enumerate(["right", "right", "lower left"])
    ]
    align_stacked_labels(labels, [dict(labels=planned)], (1000, 600))
    assert [p["start_sample"] for p in labels] == [0, 1, 2]
    boxes[1][-1] = 311
    planned[0]["position"] = "upper right"
    align_stacked_labels(labels, [dict(labels=planned)], (1000, 600))
    assert [p["start_sample"] for p in labels] == [0, 1, 2]


def test_layout_label_anchors_declared_color_over_closer_sliver():
    drop = _part("drop", [430, 260, 515, 400], 7400, [42, 154, 245])
    sliver = _part("edge", [536, 310, 546, 340], 250, [238, 204, 143])
    label = dict(
        kind="text",
        text_source="layout",
        text="തുള്ളികൾ",
        box=[560, 286, 750, 342],
        start_sample=24000,
    )
    beat = dict(phrase="വലിയ തുള്ളികൾ", drawing="A blue drop with a gold reflection", labels=[label])
    assert _label_targets([label], [drop, sliver], [beat], 1000) == {"drop": 0}


def test_layout_figure_reveals_with_insets_instead_of_leaving_face_floating():
    parts = [
        _part("glass", [180, 100, 460, 460], 60000, [120, 199, 249]),
        _part("figure", [680, 100, 795, 515], 11800, [8, 8, 8]),
        _part("eye", [696, 151, 708, 166], 165, [8, 8, 8]),
        _part("mouth", [704, 190, 739, 204], 238, [8, 8, 8]),
    ]
    beats = [
        dict(id="glass", phrase="એક ગ્લાસ", position="left", drawing="A large blue glass."),
        dict(id="viewer", phrase="જુઓ", position="right", drawing="A small black dot."),
        dict(id="line", phrase="રેખા", position="left", drawing="A black line."),
    ]
    labels = [dict(title=True, text_source="layout")]
    assignment = local_assignment(
        parts, dict(beats=beats, reveal_version=2), {}, (1000, 600), labels
    )
    assert assignment == {"glass": "glass", "figure": "viewer", "eye": "viewer", "mouth": "viewer"}


def test_drop_can_precede_rock_only_while_resting_on_its_top_edge():
    rock = _part("rock", [380, 310, 620, 530], 44800, [150, 150, 150])
    drop = _part("drop", [472, 310, 525, 360], 2150, [100, 180, 255])
    beats = [
        dict(id="drop", phrase="തുള്ളി", position="center", drawing="A round blue drop."),
        dict(
            id="rock",
            phrase="പാറ",
            position="lower center",
            drawing="A large gray rock with a small blue drop.",
        ),
    ]
    args = (
        [rock, drop],
        dict(beats=beats, reveal_version=2),
        {},
        (1000, 600),
        [dict(title=True, text_source="layout")],
    )
    assert local_assignment(*args) == {"rock": "rock", "drop": "drop"}
    drop["box"] = [472, 320, 525, 370]
    assert local_assignment(*args) == {"rock": "drop", "drop": "drop"}


def test_instant_layout_title_leaves_duration_for_drawing_without_moving_next_onset():
    second = 24000
    parts = [
        dict(id="title", kind="text", text_source="layout", start_sample=0),
        _part("water", [10, 158, 75, 265], 4800, [75, 155, 250]),
        _part("leaf", [300, 161, 690, 550], 60000, [90, 190, 90]),
        _part("end", [810, 325, 840, 366], 240, [25, 25, 25]),
    ]
    board = regions.Board(np.zeros((600, 1000, 3), np.uint8), None, parts, 0)
    track = dict(
        duration_samples=24 * second,
        cues=[
            dict(beat_id=name, start_sample=start * second, end_sample=end * second)
            for name, start, end in [("water", 0, 5), ("leaf", 6, 10), ("end", 17, 24)]
        ],
    )
    args = (board, track, 0, {p["id"]: p["id"] for p in parts[1:]}, {})
    _, events, _ = schedule(*args, director={"reveal_version": 2})
    title, water, leaf, end = events
    assert title["start_frame"] == title["end_frame"] == 0
    assert frame(second * 4) < water["end_frame"] <= frame(second * 5)
    assert leaf["start_frame"] == frame(second * 6)
    assert frame(second * 14) < leaf["end_frame"] < end["start_frame"] == frame(second * 17)
    assert end == schedule(*args)[1][-1]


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


@pytest.mark.parametrize("adjacent", [False, True])
def test_tinted_label_edges_inside_delayed_fill_keep_the_exact_spoken_cue(monkeypatch, adjacent):
    # Black lettering on blue has a tinted edge that can masquerade as
    # the body's early outline, especially after the 1.25x Lanczos resize.
    size = (250, 125)
    monkeypatch.setattr(render, "WIDTH", size[0])
    monkeypatch.setattr(render, "HEIGHT", size[1])
    rgb = np.full((100, 200, 3), [168, 220, 254], dtype=np.uint8)
    owner = np.ones((100, 200), np.int32)
    rgb[:4] = 0
    rgb[19:41, 73:83] = (125, 155, 182)
    rgb[20:40, 74:82] = (91, 112, 133)
    rgb[20:40, 75:81] = 0
    owner[20:40, 75:81] = 2
    rgb[69:76, 110:117] = (50, 100, 200)
    owner[69:76, 110:117] = 3
    if adjacent:
        rgb[15:60, 83] = 0
    parts = [
        _part("body", [0, 0, 200, 100], 18500, [168, 220, 254]),
        dict(id="word", kind="text", title=False, box=[75, 20, 81, 40]),
        _part("inside", [110, 69, 117, 76], 49, [50, 100, 200]),
    ]
    board = regions.Board(rgb, owner, parts, 0)
    events = [dict(region_id=p["id"]) for p in parts]
    event_ids, fills = _mask_owners(board, events, {p["id"]: [p["id"]] for p in parts})
    assert fills == {"body": "inside"}
    assert event_ids[1, 32] == 1 and event_ids[70, 111] == 3
    assert event_ids[30, 68] == 3 and event_ids[30, 77] == 2
    if adjacent:
        assert event_ids[30, 83] == 1
        assert event_ids[30, 74] == 1
    else:
        window = np.s_[21:53, 84:112]
        final = np.asarray(
            Image.fromarray(rgb).resize(size, Image.Resampling.LANCZOS).convert("L")
        )[window]
        ids = np.asarray(Image.fromarray(event_ids).resize(size, Image.Resampling.NEAREST))[window]
        assert (final < 190).any()
        assert np.all(ids[final < 190] == 2)
        assert not np.any(ids == 1)
        assert (ids == 3).any()


def test_repeated_fills_keep_their_outlines_and_do_not_steal_the_trunk():
    image = Image.new("RGB", (240, 260), "white")
    pen = ImageDraw.Draw(image)
    pen.rectangle((95, 36, 147, 255), fill=(155, 88, 30), outline="black", width=3)
    for x, y in [(46, 36), (144, 98)]:
        pen.ellipse((x, y, x + 52, y + 51), fill=(56, 181, 75), outline="black", width=4)
    rgb = np.asarray(image)
    painted = rgb.min(axis=2) < 250
    trunk, leaves = regions._painted_bodies(rgb, painted)
    assert np.array_equal(trunk.astype(int) + leaves, painted)
    assert trunk[62, 100] and trunk[122, 142]
    assert leaves[62, 68] and leaves[124, 170]
    assert leaves[62, 47] and leaves[124, 195]


def test_one_inset_or_tiny_highlights_do_not_make_a_repeated_group():
    hsv = np.zeros((128, 128, 3), dtype=np.uint8)
    hsv[32:80, 32:80, 0] = 65
    hsv[5:15, 5:15, 0] = 65
    assert regions._repeated_fill(hsv, np.ones((128, 128), bool)) is None


def test_connected_fiber_has_two_cuts_but_single_rectangle_has_none():
    mask = np.zeros((100, 400), bool)
    mask[:, :115] = True
    mask[43:50, :] = True
    mask[25:75, 330:] = True
    assert regions._bridges(mask) == [115, 330]
    assert regions._bridges(np.ones_like(mask)) == []


def test_heading_collision_keeps_title_owned_and_drawing_separate(monkeypatch):
    rgb = np.full((100, 400, 3), 255, np.uint8)
    title = np.zeros(rgb.shape[:2], bool)
    title[20:30, 10:65] = True
    rgb[title] = 0
    rgb[25:40, 200:215] = [0, 100, 200]
    monkeypatch.setattr(regions, "locate_text", lambda *args: [("Signal", title.copy())])
    board = regions.measure(Image.fromarray(rgb), dict(heading={"text": "Signal"}, cues=[]))
    np.testing.assert_array_equal(board.pixels, rgb)
    assert board.shift == 0
    heading, diagram = board.parts
    assert heading["title"] and heading["start_sample"] == 0
    assert heading["box"] == [10, 20, 65, 30] and (board.owner[title] == 1).all()
    assert diagram["kind"] == "graphic" and (board.owner[25:40, 200:215] == 2).all()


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


def test_vertical_bridge_preserves_each_native_pixel_once():
    ink = np.zeros((360, 240), bool)
    ink[30:130, 40:200] = True
    ink[130:250, 117:122] = True
    ink[250:320, 75:165] = True
    rgb = np.full((*ink.shape, 3), 255, np.uint8)
    rgb[ink] = 0
    layers = list(regions._graphics(rgb, ink.copy()))
    assert len(layers) == 2
    coverage = np.zeros_like(ink, dtype=np.int32)
    for x, y, mask in layers:
        h, w = mask.shape
        coverage[y : y + h, x : x + w] += mask
    np.testing.assert_array_equal(coverage, ink)
    assert layers[1][1] == 250


def test_centered_mechanism_reveals_hand_arrow_and_labeled_load_separately():
    black = [4, 4, 4]
    parts = [
        _part("wheel", [640, 120, 990, 570], 13600, black),
        _part("hand", [937, 570, 1062, 703], 3800, black),
        _part("pull", [960, 708, 1003, 790], 1200, black),
        _part("lift", [624, 459, 667, 534], 1100, black),
        _part("load", [575, 536, 713, 732], 16500, [120, 190, 242]),
    ]
    labels = [dict(kind="text", text="Bucket", start_sample=200000, box=[380, 594, 520, 646])]
    beats = [
        dict(
            id="a",
            drawing="A circle with a central axle",
            position="center",
            phrase="A rope goes over the wheel.",
        ),
        dict(
            id="b",
            drawing="A rope gripped by a hand",
            position="right",
            phrase="Grip the right end.",
        ),
        dict(id="c", drawing="A downward arrow", position="right", phrase="Pull down."),
        dict(
            id="d",
            drawing="An upward arrow over a bucket",
            position="left",
            phrase="The bucket rises.",
            labels=[dict(text="Bucket")],
        ),
    ]
    result = local_assignment(parts, {"beats": beats}, {}, (1536, 864), labels)
    assert result == {"wheel": "a", "hand": "b", "pull": "c", "lift": "d", "load": "d"}


def _layer_masks(rgb):
    ink = (rgb < 230).any(axis=2)
    counts = np.zeros_like(ink, np.int32)
    masks = []
    for x, y, mask in regions._graphics(rgb, ink.copy(), layered=True):
        h, w = mask.shape
        plane = np.zeros_like(ink)
        plane[y : y + h, x : x + w] = mask
        counts += plane
        masks.append(plane)
    np.testing.assert_array_equal(counts, ink)
    return masks


def test_shared_beam_only_splits_across_clear_space():
    rgb = np.full((340, 480, 3), 255, np.uint8)
    rgb[12:19, 32:440] = 0
    rgb[15:195, 98:104] = rgb[15:285, 367:373] = 0
    rgb[195:235, 81:121] = rgb[285:325, 350:390] = [25, 140, 192]
    left, right = _layer_masks(rgb)
    assert left[200, 100] and left[50, 100] and right[310, 370] and right[50, 370]
    rgb[55:320, 90:380] = [25, 140, 192]
    assert regions._shared_support((rgb < 230).any(axis=2)) == []


def test_touching_silhouette_and_shadow_are_taught_after_the_arrow():
    rgb = np.full((600, 1000, 3), 255, np.uint8)
    rgb[260:270, 110:460] = [5, 5, 5]
    rgb[140:535, 475:557] = [5, 5, 5]
    rgb[210:410, 557:891] = [132, 132, 132]
    masks = _layer_masks(rgb)
    parts = []
    for i, mask in enumerate(masks):
        y, x = np.nonzero(mask)
        parts.append(
            _part(
                str(i),
                [min(x), min(y), max(x) + 1, max(y) + 1],
                int(mask.sum()),
                np.median(rgb[mask], axis=0),
            )
        )
    assert len(parts) == 3
    beats = [
        dict(
            id="incoming",
            drawing="A black arrow pointing to the right",
            position="left",
            phrase="Light travels.",
        ),
        dict(
            id="blocked",
            drawing="A dark, solid student silhouette",
            position="center",
            phrase="A student blocks it.",
        ),
        dict(
            id="behind",
            drawing="A gray shadow on the wall",
            position="right",
            phrase="A shadow forms.",
        ),
    ]
    matched = local_assignment(parts, dict(beats=beats, reveal_version=2), {}, (1000, 600))
    for name, x in (("incoming", 180), ("blocked", 515), ("behind", 695)):
        assert [matched[str(i)] for i, m in enumerate(masks) if m[264, x]] == [name]


def test_dark_path_crossing_colored_outline_keeps_source_pixels():
    image = Image.new("RGB", (380, 380), "white")
    draw = ImageDraw.Draw(image)
    draw.ellipse((44, 44, 336, 336), outline=(242, 57, 67), width=5)
    draw.line([(30, 115), (288, 201), (73, 345)], fill=(10, 10, 10), width=7)
    rgb = np.asarray(image)
    masks = _layer_masks(rgb)
    assert len(masks) >= 2
    ring = next(m for m in masks if m[46, 190])
    assert ring[190, 46] and not ring[201, 288]
    assert np.asarray(image)[201, 288].tolist() == [10] * 3


def test_branches_wait_for_a_distinct_teaching_cue_and_never_float(monkeypatch):
    monkeypatch.setattr(regions, "locate_text", lambda *args: [])
    image = Image.new("RGB", (620, 490), "white")
    pen = ImageDraw.Draw(image)
    color = (247, 187, 139)
    pen.ellipse((235, 115, 520, 377), fill=color)
    for y in (36, 157, 315, 453):
        pen.line([(43, y), (340, int(y * 0.49 + 120))], fill=color, width=14)
    board = regions.measure(image, dict(heading={"text": ""}, cues=[]), layered=True)
    assert len(board.parts) >= 4
    assert np.array_equal(board.pixels, np.asarray(image))
    assert sum(p["pixels"] for p in board.parts) == int(((board.pixels < 230).any(axis=2)).sum())
    body, *branches = board.parts
    assert all(p["branch_of"] == body["id"] for p in branches)
    beats = [
        dict(
            id="a", drawing="A broad peach body", position="center", phrase="Look at the cell body."
        ),
        dict(
            id="b",
            drawing="Several slender peach branches",
            position="left",
            phrase="It receives many inputs.",
        ),
    ]
    result = local_assignment(board.parts, dict(beats=beats, reveal_version=2), {}, image.size)
    assert result[body["id"]] == "a" and all(result[b["id"]] == "b" for b in branches)
    beats[1]["drawing"] = "The same body in view"
    assert set(
        local_assignment(board.parts, dict(beats=beats, reveal_version=2), {}, image.size).values()
    ) == {"a"}


def test_large_structure_can_finish_during_explanation_but_never_past_next_onset():
    second = 24000
    parts = [
        _part("body", [0, 60, 735, 565], 215000, [178, 224, 255]),
        _part("dot", [820, 430, 833, 442], 120, [0, 155, 158]),
        dict(id="title", kind="text", box=[410, 5, 512, 30], start_sample=second * 3),
    ]
    board = regions.Board(np.zeros((600, 1000, 3), np.uint8), None, parts, 0)
    track = dict(
        duration_samples=second * 15,
        words=[],
        cues=[
            dict(beat_id="a", start_sample=0, end_sample=2 * second),
            dict(beat_id="b", start_sample=2 * second, end_sample=7 * second),
            dict(beat_id="c", start_sample=7 * second, end_sample=9 * second),
            dict(beat_id="d", start_sample=9 * second, end_sample=15 * second),
        ],
    )
    options = (board, track, 0, {"body": "a", "dot": "c"}, {})
    _, classic, _ = schedule(*options)
    count, updated, _ = schedule(*options, director={"reveal_version": 2})
    label, body, dot = updated
    assert label["start_frame"] == label["end_frame"] == frame(second * 3)
    assert body["start_frame"] == classic[1]["start_frame"] == 0
    assert classic[1]["end_frame"] <= frame(2 * second) < body["end_frame"] < dot["start_frame"]
    assert dot == classic[2] and dot["start_frame"] == frame(second * 7)
    assert dot["end_frame"] < count


def test_cluster_gets_time_for_each_object_without_advancing_spoken_release():
    second = 24_000
    parts = [
        _part(str(i), [400 + i * 50, 250, 447 + i * 50, 297], 1900, [130, 190, 240])
        for i in range(5)
    ]
    parts.append(_part("dot", [750, 200, 758, 208], 50, [50, 200, 180]))
    board = regions.Board(np.zeros((600, 1000, 3), np.uint8), None, parts, 0)
    track = dict(
        duration_samples=second * 10,
        words=[dict(text="released", start_sample=second * 8)],
        cues=[
            dict(beat_id="objects", start_sample=0, end_sample=2 * second),
            dict(beat_id="release", start_sample=2 * second, end_sample=10 * second),
        ],
    )
    assignment = {str(i): "objects" for i in range(5)} | {"dot": "release"}
    args = (board, track, 0, assignment, {"dot": "released"})
    _, prior, _ = schedule(*args)
    _, now, _ = schedule(*args, director={"reveal_version": 2})
    assert prior[0]["end_frame"] <= frame(2 * second)
    assert frame(4 * second) <= now[0]["end_frame"] < frame(5 * second)
    assert now[1] == prior[1] and now[1]["start_frame"] == frame(8 * second)
    for p in parts[:-1]:
        p["pixels"] = 40
    assert schedule(*args, director={"reveal_version": 2})[1] == prior
