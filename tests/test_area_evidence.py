"""Visual evidence must be stronger than proximity to a number."""

import json

import cv2
import numpy as np
import pytest
from PIL import Image

from chalk.animation.area_evidence import area_findings


def _example(root, *, correct=False, case=""):
    rgb = np.full((600, 1000, 3), 255, np.uint8)
    color = (100, 184, 250)
    for x in (80, 640):
        if x == 80:
            last = (360, 400) if correct else (220, 260)
            cv2.fillConvexPoly(rgb, np.array([(80, 120), (80, 400), last]), color)
            cv2.line(rgb, (80, 120), (360, 400), (88, 88, 88), 3)
        else:
            cv2.rectangle(rgb, (640, 120), (780, 400 if correct else 260), color, -1)
            cv2.line(rgb, (640, 260), (920, 260), (88, 88, 88), 3)
            cv2.line(rgb, (780, 120), (780, 400), (88, 88, 88), 3)
        cv2.rectangle(rgb, (x, 120), (x + 280, 400), (0, 0, 0), 5)
        if case == "open":
            rgb[110:135, x + 120 : x + 145] = 255
        if case == "two_colors":
            cv2.rectangle(rgb, (x + 170, 139), (x + 250, 228), (236, 91, 23), -1)
    png = root / "panels.png"
    Image.fromarray(rgb).save(png)
    return png, {
        "graphics": [
            dict(
                id="panel-a",
                kind="illustration",
                bounds=dict(x=80, y=200, width=280, height=467),
                description="A square. Fill the upper-left half blue.",
                internal_details=["The blue fill covers 50% of the area."],
                fill_color="#9ED2FF",
            ),
            dict(
                id="panel-b",
                kind="illustration",
                bounds=dict(x=640, y=200, width=280, height=467),
                description="A rectangular grid. Fill the top-left and bottom-left cells blue.",
                fill_color="#9ED2FF",
            ),
        ],
        "texts": [dict(text="2/4", bounds=dict(x=720, y=700, width=120, height=50))],
    }


def test_gross_mismatch_for_each_panel_keeps_the_existing_diagonal_and_dividers(tmp_path):
    png, design = _example(tmp_path)
    before = png.read_bytes(), json.dumps(design)
    left, right = area_findings(png, design)
    assert [left["element_id"], right["element_id"]] == ["panel-a", "panel-b"]
    for result in (left, right):
        assert result["measured"] == pytest.approx(0.25, abs=0.025)
        assert result["expected"] == 0.5
        assert "#9ED2FF" in result["instruction"] and "dividers" in result["instruction"]
    assert "below the existing diagonal" in left["instruction"]
    assert "upper-left" not in left["instruction"]
    assert "Keep the top-left cell filled" in right["instruction"]
    assert "Paint the entire empty bottom-left cell" in right["instruction"]
    assert "bottom edge" in right["instruction"]
    assert before == (png.read_bytes(), json.dumps(design))


@pytest.mark.parametrize(
    "target, extension",
    [
        ("top-left and top-right", "right edge"),
        ("top-left and bottom-right", None),
        ("bottom-left and bottom-right", None),
        ("two adjacent", None),
    ],
)
def test_grid_direction_needs_both_explicit_and_measured_locations(tmp_path, target, extension):
    png, design = _example(tmp_path)
    design["graphics"][1]["description"] = f"A square grid. Fill the {target} cells blue."
    right = area_findings(png, design)[1]["instruction"]
    if extension:
        assert "Paint the entire empty top-right cell" in right and extension in right
    else:
        assert "empty" not in right and "center divider" not in right


@pytest.mark.parametrize("case", ["correct", "open", "two_colors"])
def test_only_closed_unambiguous_single_color_mismatches_count(tmp_path, case):
    assert not area_findings(*_example(tmp_path, correct=case == "correct", case=case))


@pytest.mark.parametrize(
    "case",
    [
        "wrong_color",
        "invalid_color",
        "other_shape",
        "opacity",
        "no_quantity",
        "no_bounds",
        "conflict",
        "ambiguous",
        "invalid_fraction",
        "unrelated_label",
        "same_id",
        "non_area",
    ],
)
def test_insufficient_or_conflicting_design_evidence_is_ignored(tmp_path, case):
    png, design = _example(tmp_path)
    panel = design["graphics"].pop()
    design["graphics"] = [panel]
    if case == "wrong_color":
        panel["fill_color"] = "#FF7711"
    if case == "invalid_color":
        panel["fill_color"] = "unknown"
    if case == "other_shape":
        panel["description"] = "A bus. Fill the windows blue."
    if case == "opacity":
        panel["description"] = "A square with blue fill at 50% opacity."
        design["texts"] = []
    if case == "no_quantity":
        design["texts"] = []
    if case == "no_bounds":
        del panel["bounds"]
    if case == "conflict":
        panel["internal_details"] = ["Fill exactly 1/4 of the area."]
    if case == "ambiguous":
        design["graphics"].append(dict(panel, id="unclear"))
    if case == "invalid_fraction":
        design["texts"][0]["text"] = "1/0"
    if case == "unrelated_label":
        design["texts"][0]["bounds"]["x"] = 180
    if case == "same_id":
        design["graphics"].append(dict(panel))
    if case == "non_area":
        panel["description"] = (
            "A square. Fill its corner with blue. A note says 70% of people agree."
        )
        design["texts"] = []
    assert not area_findings(png, design)


def test_ratio_other_than_half_and_multiple_layouts(tmp_path):
    png, design = _example(tmp_path, correct=True)
    design["graphics"][0]["internal_details"] = ["Fill 1/4 of the square."]
    design["graphics"][0]["description"] = "A square. Fill a quarter blue."
    design["texts"][0]["text"] = "75%"
    rows = area_findings(png, design)
    assert [row["expected"] for row in rows] == [0.25, 0.75]
    assert all(row["measured"] == pytest.approx(0.5, abs=0.02) for row in rows)
