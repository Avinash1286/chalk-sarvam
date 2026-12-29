import numpy as np
import pytest
from PIL import Image, ImageDraw

from chalk.animation.contact_recovery import (
    _captions_in_rows,
    _floating_outline,
    _joined_leader,
    _lane,
    recover_contacts,
)
from chalk.animation.pixel_cache import components


def _region(name, x, y, width, height, kind="graphic"):
    return dict(
        id=name,
        kind=kind,
        description=name,
        pixel_mode="all",
        boxes=[dict(x=5 * x, y=5 * y, width=5 * width, height=5 * height)],
    )


def _example(tmp_path, *, joined=False):
    image = Image.new("RGB", (200, 200), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 80, 64, 145), fill="blue")
    draw.rectangle((110, 80, 180, 145), fill="red")
    draw.line((64 if joined else 69, 105, 105, 105), fill="black", width=3)
    draw.line((99, 100, 105, 105, 99, 110), fill="black", width=2)
    # A joined-up word. The real mapper separately reads the complete mask.
    draw.line((72, 30, 72, 42, 83, 42, 83, 30, 91, 42, 99, 30, 99, 42), fill="black", width=3)
    path = tmp_path / "scene.png"
    image.save(path)
    regions = [
        _region("source", 19, 79, 70, 68),
        _region("target", 90, 79, 92, 68),
        _region("link", 68, 100, 39, 10),
        _region("label", 70, 28, 32, 17, "text"),
    ]
    design = dict(
        graphics=[dict(id=name, kind="illustration") for name in ("source", "target")]
        + [dict(id="link", kind="arrow")],
        texts=[dict(id="label", text="LM")],
    )
    return path, regions, design


def test_overlapping_boxes_retain_complete_ink_and_paper(tmp_path):
    image, regions, design = _example(tmp_path)
    source = image.read_bytes()
    result = recover_contacts(image, regions, design, tmp_path)
    assert result
    masks = {r["id"]: np.asarray(Image.open(r["mask"])) == 255 for r in result}
    assert np.all(sum(mask.astype(int) for mask in masks.values()) == 1)
    assert masks["link"][105, 69:106].all()
    assert masks["link"][100, 99] and masks["link"][110, 99]
    assert masks["source"][105, 64] and masks["target"][105, 110]
    assert masks["label"][42, 72:84].all()
    assert source == image.read_bytes()


def test_refuse_real_contact_or_competing_lanes(tmp_path):
    assert recover_contacts(*_example(tmp_path, joined=True), tmp_path) is None
    image, regions, design = _example(tmp_path)
    regions.append(_region("second", 68, 100, 39, 10))
    design["graphics"].append(dict(id="second", kind="leader_line"))
    assert recover_contacts(image, regions, design, tmp_path) is None


@pytest.mark.parametrize("vertical", [False, True])
def test_lane_rejects_parallel_ink_outside_the_measured_band(vertical):
    stats = np.array([[0, 0, 0, 0, 0], [5, 57, 110, 4, 440]])
    box = (0, 45, 120, 55)
    if vertical:
        stats = stats[:, [1, 0, 3, 2, 4]]
        box = (45, 0, 55, 120)
    assert _lane(stats, np.zeros(len(stats), int), box) is None


@pytest.mark.parametrize("vertical", [False, True])
def test_dashes_need_aligned_full_run(vertical):
    stats = np.array([[0, 0, 0, 0, 0], *[[x, 48, 16, 4, 64] for x in range(0, 119, 24)]])
    assigned = np.zeros(len(stats), int)
    box = (0, 45, 120, 55)
    if vertical:
        stats = stats[:, [1, 0, 3, 2, 4]]
        box = (45, 0, 55, 120)
    assert _lane(stats, assigned, box) == [1, 2, 3, 4, 5]
    stats[3, 0 if vertical else 1] += 5
    assert _lane(stats, assigned, box) is None


def test_same_beat_leader_requires_a_continuous_narrow_path_to_second_panel():
    owners = np.zeros((80, 160), np.uint16)
    owners[20:70, 10:79] = 1
    owners[41:44, 79:110] = 1
    owners[10:60, 115:151] = 2
    boxes = {1: (10, 20, 110, 70), 2: (115, 10, 151, 60), 3: (85, 25, 98, 37)}
    labels = owners.copy()
    far = {**boxes, 3: (85, 1, 98, 7)}
    assert not _joined_leader(owners.copy(), labels, far, 1, 2, 3)
    assert _joined_leader(owners, labels, boxes, 1, 2, 3)
    assert (owners[41:44, 79:110] == 3).all()
    assert (owners[20:70, 10:79] == 1).all()
    labels[:, 89] = 0
    assert not _joined_leader(labels.copy(), labels, boxes, 1, 2, 3)


def test_recover_attached_leader_only_on_verified_endpoints_and_shared_beat(tmp_path):
    path, regions, design = _example(tmp_path)
    image = Image.new("RGB", (200, 200), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 80, 80, 145), fill="blue")
    draw.rectangle((120, 80, 180, 145), fill="red")
    draw.line((80, 110, 114, 110), fill="black", width=3)
    draw.line((70, 63, 120, 63), fill="black", width=3)
    draw.line((72, 30, 72, 42, 83, 42, 83, 30, 91, 42, 99, 30, 99, 42), fill="black", width=3)
    image.save(path)
    regions[:3] = [
        _region("source", 19, 79, 96, 68),
        _region("target", 120, 79, 62, 68),
        _region("link", 65, 58, 58, 10),
    ]
    regions.append(_region("leader", 90, 90, 10, 10))
    design["graphics"][0]["beat_id"] = "b1"
    design["graphics"].append(
        dict(
            id="leader",
            kind="illustration",
            arrow_route="Across the gap",
            beat_id="b2",
            source_id="source",
            destination_id="target",
        )
    )
    assert recover_contacts(path, regions, design, tmp_path) is None
    design["graphics"][-1]["beat_id"] = "b1"
    result = recover_contacts(path, regions, design, tmp_path)
    assert result
    masks = {r["id"]: np.asarray(Image.open(r["mask"])) == 255 for r in result}
    assert masks["source"][110, 80] and masks["leader"][110, 81:115].all()
    assert masks["target"][110, 120] and masks["link"][63, 70:121].all()


def test_colored_mark_cannot_join_a_pair_of_overlapping_text_selectors(monkeypatch):
    rgb = np.full((60, 80, 3), 255, np.uint8)
    rgb[5:15, 10:30] = 0
    rgb[5:10, 32:36] = [0, 190, 255]
    rgb[20:30, 10:30] = 0
    _, labels, stats, _ = components(rgb.min(axis=2) < 180)
    boxes = {1: (2, 2, 45, 18), 2: (2, 16, 45, 33)}
    monkeypatch.setattr(
        "chalk.animation.contact_recovery._detect_text_lines_cv",
        lambda *_: [{"cids": [1, 2, 3]}],
    )
    assert not _captions_in_rows(rgb, labels, stats, boxes, [1, 2], np.zeros(len(stats), int))


@pytest.mark.parametrize("case", ["match", "filled", "neutral", "unplanned", "distant", "inside"])
def test_floating_outline_requires_a_unique_nearby_planned_host(case):
    image = Image.new("RGB", (100, 100), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((15, 46, 79, 92), fill="blue")
    draw.rectangle(
        (29, 20, 61, 43),
        outline="black" if case == "neutral" else "orange",
        width=2,
        fill="orange" if case == "filled" else None,
    )
    if case == "inside":
        draw.line((36, 28, 44, 31), fill="black")
    rgb = np.array(image)
    _, labels, stats, _ = components(rgb.min(axis=2) < 180)
    owners = np.zeros(len(stats), int)
    owners[labels[60, 50]] = 1
    drawings = {1: {"internal_details": [] if case == "unplanned" else ["empty outline above"]}}
    boxes = {1: (14, 60 if case == "distant" else 46, 80, 93)}
    assert _floating_outline(rgb, labels, stats, boxes, drawings, [1], owners) == (case == "match")
    if case == "match":
        assert owners[labels[20, 29]] == 1
