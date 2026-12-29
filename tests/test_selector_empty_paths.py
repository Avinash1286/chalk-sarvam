import pytest

from chalk.animation.annotation import checked_region_selectors
from chalk.storyboard.core import PlanError, Region


def measured(boxes, polygons):
    item = Region(
        id="figure",
        kind="graphic",
        boxes=boxes,
        polygons=polygons,
        pixel_mode="all",
        observed_text="",
        description="The complete object",
    )
    return checked_region_selectors(
        {"regions": [item.model_dump()]},
        {"graphics": [{"id": "figure"}], "texts": []},
    )


def test_empty_paths_have_no_area_and_leave_valid_selectors_intact():
    box = {"x": 30, "y": 200, "width": 300, "height": 150}
    assert measured([box], [[]]) == measured([box], [])
    triangle = [1, 1, 2, 3, 4, 5]
    assert measured([], [[], triangle]) == measured([], [triangle])
    with pytest.raises(PlanError, match="needs a measured selector"):
        measured([], [[]])
    with pytest.raises(PlanError, match="at least 3"):
        measured([box], [[1, 2, 3, 4]])
