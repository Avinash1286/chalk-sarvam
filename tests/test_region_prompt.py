"""Exercise the actual picture prompt, including replay of older paid inputs."""

import pytest

from chalk.storyboard import adapter, projection
from tests.test_storyboard_adapter import _lesson


def test_spacing_is_versioned_and_does_not_invent_connectors(tmp_path, monkeypatch):
    lesson = _lesson()
    with monkeypatch.context() as patch:
        patch.setattr(adapter, "ILLUSTRATION_VERSION", 8)
        _, old = adapter.freeze_direction(*lesson, tmp_path / "old")
    _, resumed = adapter.freeze_direction(*lesson, tmp_path / "old")
    _, current = adapter.freeze_direction(*lesson, tmp_path / "new")
    assert resumed == old and "unbroken band" not in old
    assert "unbroken band of white" in current
    assert "physical contact" in current and "white between rows" in current
    assert "connector" not in current and "arrowhead" not in current


@pytest.mark.parametrize(
    ("kind", "description", "route", "tip"),
    [
        ("arrow", "Flow", "From left edge of g1 to right edge of g2", "left"),
        ("leader_line", "Flow arrow", "From left to right edge, arrowhead pointing right", "right"),
        ("arrow", "Motion", "From left edge, straight upward", "upper"),
        ("arrow", "Return", "Diagonal up-left through the lane", "upper-left"),
        ("leader_line", "Thin line", "From left edge of g1 to right edge of g2", None),
        ("leader_line", "Headless line", "From left edge, no arrowhead", None),
        ("arrow", "Double-headed arrow", "Between the two objects", None),
    ],
)
def test_route_uses_motion_or_endpoint_geometry_instead_of_first_edge(
    kind, description, route, tip
):
    item = dict(
        kind=kind,
        description=description,
        arrow_route=route,
        source_id="g1",
        destination_id="g2",
        fill_color="#080808",
    )
    design = dict(
        graphics=[
            dict(id="g1", bounds=dict(x=700, y=400, width=100, height=100)),
            dict(id="g2", bounds=dict(x=200, y=400, width=100, height=100)),
        ],
        texts=[],
    )
    text = projection.visible_graphic(item, design, version=9)
    if tip:
        assert f"single arrowhead at the {tip} end" in text
    else:
        assert "single arrowhead" not in text
    assert "g1" not in text and "g2" not in text


def test_caption_belongs_to_one_column_not_the_whole_panorama():
    def item(x, y, width):
        return dict(
            kind="illustration", beat_id="b1", bounds=dict(x=x, y=y, width=width, height=90)
        )

    caption = item(60, 780, 230)
    view = item(50, 470, 245)
    wide = item(40, 195, 920)
    assert projection.caption_anchor(caption, [wide, view]) == (None, "")
    assert projection.caption_anchor(caption, [wide, view], aligned_columns=True) == (view, "below")
    assert projection.caption_anchor(
        caption, [wide, view, item(70, 570, 250)], aligned_columns=True
    ) == (None, "")


def test_preserve_named_terminal_and_legacy_prompt(tmp_path, monkeypatch):
    item = dict(
        kind="arrow",
        description="Move from the cart toward the kiosk",
        arrow_route="single arrowhead at the kiosk's left edge",
        source_id="g1",
        destination_id="g2",
        fill_color="#080808",
    )
    design = dict(
        graphics=[
            dict(id="g1", bounds=dict(x=100, y=200, width=100, height=200)),
            dict(id="g2", bounds=dict(x=400, y=200, width=100, height=200)),
        ],
        texts=[],
    )
    prompt = projection.visible_graphic(item, design, version=10)
    assert "right end" in prompt and "kiosk's left edge" in prompt
    assert "kiosk's left edge" not in projection.visible_graphic(item, design, version=9)
    with monkeypatch.context() as patch:
        patch.setattr(adapter, "ILLUSTRATION_VERSION", 9)
        _, old = adapter.freeze_direction(*_lesson(), tmp_path / "v9")
    _, resumed = adapter.freeze_direction(*_lesson(), tmp_path / "v9")
    _, current = adapter.freeze_direction(*_lesson(), tmp_path / "latest")
    assert old == resumed and "text placements" not in old
    assert "text placements" in current and "never inherits its caption" in current


@pytest.mark.parametrize(("entry", "exit_side"), [("left", "right"), ("right", "left")])
def test_refracted_ray_inset_keeps_direction_and_frozen_inputs(
    tmp_path, monkeypatch, entry, exit_side
):
    lesson = _lesson()
    design = lesson[2]
    design["composition"] = (
        f"Light travels from a submerged coin through a horizontal water surface "
        f"to an eye above at upper {exit_side}. Show the apparent point."
    )
    graphic = design["graphics"][0]
    graphic["description"] = (
        f"Horizontal water surface. A gold ray arrives from the lower {entry}, "
        f"touches the surface, then leaves toward the upper {entry} at a shallower slope."
    )
    with monkeypatch.context() as patch:
        patch.setattr(adapter, "ILLUSTRATION_VERSION", 10)
        _, old = adapter.freeze_direction(*lesson, tmp_path / "old")
    _, current = adapter.freeze_direction(*lesson, tmp_path / "new")
    _, replay = adapter.freeze_direction(*lesson, tmp_path / "old")
    assert old == replay and f"leaves toward the upper {entry}" in replay
    assert f"leaves toward the upper {exit_side}" in current
    assert "apparent point on it BELOW the waterline" in current
    assert "apparent point on it BELOW the waterline" not in old
    design["composition"] += " Also include a reflected ray."
    _, reflection = adapter.freeze_direction(*lesson, tmp_path / "reflected")
    assert f"leaves toward the upper {entry}" in reflection
    assert "apparent point on it BELOW the waterline" not in reflection


def test_submerged_viewer_does_not_inherit_above_water_guidance(tmp_path):
    lesson = _lesson()
    lesson[2]["composition"] = (
        "An incident ray from above crosses the water surface to a submerged observer."
    )
    _, prompt = adapter.freeze_direction(*lesson, tmp_path)
    assert "flatter in air" not in prompt


def test_opening_observation_does_not_add_a_ray_from_an_exclusion(tmp_path):
    lesson = _lesson()
    design = lesson[2]
    design["composition"] = "Submerged tip below the water surface. Eye above."
    design["graphics"][0]["description"] = "A blue straw. No rays, no eye."
    design["graphics"][1]["description"] = "Eye facing the straw. No light rays or lines."
    _, prompt = adapter.freeze_direction(*lesson, tmp_path)
    assert "flatter in air" not in prompt
