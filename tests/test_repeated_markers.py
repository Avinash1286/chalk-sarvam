"""A matching detail can establish the later cue for free markers in an overview."""

import cv2
import numpy as np
import pytest
from PIL import Image

from chalk.animation import pixel_cache
from chalk.animation.glyph_recovery import _store_mask
from chalk.animation.repeated_markers import joined_tip, separate_binding, separate_markers


def _sample(root, *, change_side=False):
    rgb = np.full((480, 720, 3), 255, np.uint8)
    red = (245, 101, 88)
    for y in [115, 355]:
        left = (125, 200, 250)
        right = (210, 179, 244) if y == 115 or not change_side else (120, 231, 69)
        cv2.rectangle(rgb, (120, y - 72), (265, y + 72), left, -1)
        cv2.rectangle(rgb, (430, y - 72), (550, y + 72), right, -1)
        cv2.circle(rgb, (224, y), 9, red, -1)
        cv2.circle(rgb, (175, y), 24, (255, 255, 255), -1)
        cv2.circle(rgb, (175, y), 9, red, -1)
        for shift in [-42, 0, 42]:
            cv2.circle(rgb, (335, y + shift), 9, red, -1)
    cv2.putText(rgb, "LABEL", (150, 235), cv2.FONT_HERSHEY_SIMPLEX, 1, red, 3)
    png = root / "board.png"
    Image.fromarray(rgb).save(png)
    rows = np.indices(rgb.shape[:2])[0]
    regions = [
        {
            "id": name,
            "kind": "text" if name == "caption" else "graphic",
            "pixel_mode": "all",
            "mask": _store_mask(root / "masks", owned),
        }
        for name, owned in [
            ("wide", rows < 200),
            ("detail", rows >= 250),
            ("caption", (rows >= 200) & (rows < 250)),
        ]
    ]
    board = {
        "scene": {"beats": [{"id": "first"}, {"id": "later"}]},
        "design": {
            "graphics": [
                dict(
                    id="wide",
                    beat_id="first",
                    kind="illustration",
                    description="Two sides of a gap.",
                ),
                dict(
                    id="detail",
                    beat_id="later",
                    kind="illustration",
                    description="Red particles in the gap.",
                    fill_color="#F56558",
                ),
            ]
        },
    }
    return png, board, regions, root


def test_only_free_copies_move_to_their_later_detail(tmp_path):
    png, board, regions, root = _sample(tmp_path)
    revised, count = separate_markers(png, board, regions, root)
    assert count == 3
    assert revised[-1] == regions[-1]
    masks = [pixel_cache.mask(r["mask"]) >= 128 for r in revised]
    assert np.all(np.sum(masks, axis=0) == 1)
    assert masks[0][115, 175] and masks[0][115, 224]
    assert all(masks[1][y, 335] for y in (73, 115, 157, 313, 355, 397))
    assert separate_markers(png, board, revised, root) is None


@pytest.mark.parametrize(
    "case",
    ["color", "sides", "absent", "unknown", "mismatch", "earlier", "caption", "title", "missing"],
)
def test_insufficient_evidence_keeps_approved_ownership(tmp_path, case):
    png, board, regions, root = _sample(tmp_path, change_side=case == "sides")
    first, target = board["design"]["graphics"]
    if case == "color":
        target["fill_color"] = "#00ff00"
    if case == "absent":
        target.pop("fill_color")
    if case == "unknown":
        target["fill_color"] = "?"
    if case == "mismatch":
        target["beat_id"] = "unknown"
    if case == "earlier":
        board["scene"]["beats"].reverse()
    if case == "caption":
        regions[0]["kind"] = "text"
    if case == "title":
        first["description"] = "Particles in the gap are already visible."
    if case == "missing":
        target.pop("description")
    assert separate_markers(png, board, regions, root) is None
    assert not (root / "markers").exists()


def _illustrated_masks(root, rgb, items):
    png = root / "plate.png"
    Image.fromarray(rgb).save(png)
    rows, regions = [], []
    for key, description, mask in items:
        rows.append(
            dict(
                id=key,
                kind="illustration",
                beat_id=key,
                description=description,
                fill_color="#F7C948",
            )
        )
        regions.append(
            dict(id=key, kind="graphic", pixel_mode="all", mask=_store_mask(root / "masks", mask))
        )
    return (
        png,
        dict(scene=dict(beats=[dict(id=row["id"]) for row in rows]), design=dict(graphics=rows)),
        regions,
        root,
    )


def _junction(root, *, horizontal=False):
    rgb = np.full((480, 720, 3), 255, np.uint8)
    amber = (247, 185, 23)
    cv2.rectangle(rgb, (60, 100), (230, 350), (112, 181, 239), -1)
    cv2.rectangle(rgb, (460, 100), (625, 350), (188, 144, 211), -1)
    for x, y in [
        (190, 235),
        (270, 225),
        (330, 230),
        (353, 258),
        (400, 230),
        (463, 130),
        (463, 235),
        (463, 304),
    ]:
        cv2.circle(rgb, (x, y), 10, amber, -1)
    x = np.indices(rgb.shape[:2])[1]
    if horizontal:
        rgb, x = rgb.transpose(1, 0, 2), x.T
    return _illustrated_masks(
        root,
        rgb,
        [
            ("sender", "A cell.", x < 290),
            ("receiver", "Receptors on the receiving membrane.", x >= 440),
            ("free", "Small dots floating in the gap.", (x >= 290) & (x <= 375)),
            ("bound", "Dots seated in receptors.", (x > 375) & (x < 440)),
        ],
    )


def test_release_then_binding_keeps_stored_molecules_and_their_container(tmp_path):
    args = _junction(tmp_path)
    revised, count = separate_binding(*args)
    assert count == 3
    masks = [pixel_cache.mask(r["mask"]) >= 128 for r in revised]
    assert np.all(np.sum(masks, axis=0) == 1)
    assert masks[0][235, 190] and masks[1][225, 500]
    assert all(masks[2][y, x] for x, y in [(270, 225), (330, 230), (400, 230)])
    assert all(masks[3][y, 463] for y in [130, 235, 304])
    assert separate_binding(args[0], args[1], revised, args[-1]) is None


@pytest.mark.parametrize("horizontal", [False, True])
@pytest.mark.parametrize(
    "surface, action",
    [
        ("A mesh filter.", "Particles trapped on the filter."),
        ("A bar magnet.", "Particles stuck to the magnet."),
    ],
)
def test_free_then_captured_on_a_named_surface(tmp_path, horizontal, surface, action):
    args = _junction(tmp_path, horizontal=horizontal)
    _, host, free, bound = args[1]["design"]["graphics"]
    host["description"] = surface
    free["description"] = "Particles drifting in water."
    bound["description"] = action
    revised, count = separate_binding(*args)
    masks = [pixel_cache.mask(r["mask"]) >= 128 for r in revised]
    assert count == 3 and np.all(np.sum(masks, axis=0) == 1)
    if horizontal:
        masks = [m.T for m in masks]
    assert masks[0][235, 190] and masks[1][225, 500]
    assert masks[2][230, 400] and masks[3][235, 463]


@pytest.mark.parametrize(
    "case",
    [
        "same_cue",
        "different_color",
        "unclear",
        "missing_mask",
        "label",
        "ambiguous",
        "other",
        "negative",
    ],
)
def test_binding_needs_a_later_cue_for_the_same_particle(tmp_path, case):
    png, board, regions, root = _junction(tmp_path)
    item = board["design"]["graphics"][-1]
    if case == "same_cue":
        item["beat_id"] = "free"
    if case == "different_color":
        item["fill_color"] = "#845160"
    if case == "unclear":
        item["description"] = "Dots at another location."
    if case == "missing_mask":
        del regions[1]["mask"]
    if case == "label":
        regions[0]["kind"] = "text"
    if case == "ambiguous":
        board["design"]["graphics"][0]["description"] = "A second set of receptors."
    if case == "other":
        item["description"] = "Dots trapped in a filter."
    if case == "negative":
        item["description"] = "Dots not seated in receptors."
    assert separate_binding(png, board, regions, root) is None


def _track(tmp_path, x, host, point):
    rgb = np.full((480, 720, 3), 255, np.uint8)
    sky = (131, 179, 225)
    cv2.rectangle(rgb, (40, 145), (185, 300), sky, -1)
    cv2.line(rgb, (185, 225), (470, 225), sky, 7)
    cv2.circle(rgb, (470, 225), 15, sky, -1)
    cv2.circle(rgb, (x, 225), 11, (247, 185, 23), -1)
    y, xs = np.indices(rgb.shape[:2])
    cut = (np.abs(xs - x) < 18) & (np.abs(y - 220) < 12)
    return _illustrated_masks(
        tmp_path,
        rgb,
        [("body", host, ~cut), ("pulse", point, cut)],
    )


@pytest.mark.parametrize("x", [210, 415])
@pytest.mark.parametrize(
    "host, point",
    [
        ("A fiber.", "A circular pulse on the fiber."),
        ("A winding track.", "A point moving along the track."),
    ],
)
def test_delay_only_a_small_tip_separated_by_a_later_pulse(tmp_path, x, host, point):
    args = _track(tmp_path, x, host, point)
    revised, count = joined_tip(*args)
    masks = [pixel_cache.mask(r["mask"]) >= 128 for r in revised]
    assert count > 0 and masks[1][225, 470] and masks[1][235, x] and masks[0][225, x - 20]
    assert np.all(np.sum(masks, axis=0) == 1)
    assert joined_tip(args[0], args[1], revised, tmp_path) is None


@pytest.mark.parametrize("point", ["A dot on the track.", "A point moving along the cable."])
def test_matching_geometry_alone_does_not_delay_a_track(tmp_path, point):
    assert joined_tip(*_track(tmp_path, 415, "A winding track.", point)) is None


def test_an_independent_pulse_cannot_delay_a_connected_structure(tmp_path):
    rgb = np.full((480, 720, 3), 255, np.uint8)
    cv2.line(rgb, (170, 235), (485, 235), (110, 165, 223), 9)
    cv2.circle(rgb, (360, 180), 11, (247, 185, 23), -1)
    cut = np.indices(rgb.shape[:2])[0] < 210
    args = _illustrated_masks(
        tmp_path, rgb, [("body", "A fiber.", ~cut), ("pulse", "A round pulse.", cut)]
    )
    assert joined_tip(*args) is None


@pytest.mark.parametrize("shape", ["circle", "rectangle", "triangle"])
def test_partial_fill_keeps_the_whole_perimeter_on_the_original_cue(tmp_path, shape):
    from chalk.animation.repeated_markers import separate_shading

    rgb = np.full((300, 400, 3), 255, dtype=np.uint8)
    inside = np.zeros((300, 400), dtype=np.uint8)
    if shape == "circle":
        cv2.circle(inside, (200, 150), 113, 1, -1)
    elif shape == "triangle":
        cv2.fillPoly(inside, [np.array([[200, 18], [70, 270], [330, 270]])], 1)
    else:
        cv2.rectangle(inside, (60, 30), (340, 270), 1, -1)
    _, col = np.indices(inside.shape)
    rgb[inside == 1] = (250, 201, 40)
    rgb[(inside == 1) & (col < 200)] = (95, 199, 250)
    contours, _ = cv2.findContours(inside, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(rgb, contours, 0, (12, 12, 12), 6)
    png = tmp_path / "board.png"
    Image.fromarray(rgb).save(png)
    regions = [
        dict(id=k, kind="graphic", pixel_mode="all", mask=_store_mask(tmp_path / "sources", m))
        for k, m in [("whole", col >= 200), ("shade", col < 200)]
    ]
    host = dict(
        id="whole",
        kind="illustration",
        beat_id="b1",
        description=f"Whole {shape} with black outline.",
        bounds=dict(x=100, y=100, width=800, height=800),
    )
    fill = dict(
        id="shade",
        kind="illustration",
        beat_id="b2",
        description=f"Left half of the {shape} shaded light blue.",
        fill_color="#5FC7FA",
        bounds=dict(x=100, y=100, width=400, height=800),
    )
    board = {"scene": {"beats": [{"id": "b1"}, {"id": "b2"}]}, "design": {"graphics": [host, fill]}}
    result, count = separate_shading(png, board, regions, tmp_path)
    masks = [pixel_cache.mask(r["mask"]) >= 128 for r in result]
    assert count > 0 and np.all(masks[0] ^ masks[1])
    assert masks[0][rgb[:, :, 0] == 12].all()
    assert masks[1][rgb[:, :, 0] == 95].all()
    fill["bounds"]["x"] = 810
    assert separate_shading(png, board, regions, tmp_path) is None
    fill["bounds"]["x"] = 100
    fill["description"] = f"A second {shape} nearby."
    assert separate_shading(png, board, regions, tmp_path) is None
