"""Exercise native-color stroke recovery and its fail-closed boundaries."""

import cv2
import numpy as np
import pytest
from PIL import Image

from chalk.animation import mapping, pixel_cache
from chalk.animation.annotation import checked_region_selectors, inspect_ownership
from chalk.animation.selector_recovery import anchored_component_masks
from chalk.animation.stroke_recovery import recover_strokes
from chalk.storyboard.core import PlanError


def _diagram(tmp_path, *, thickness=5, orphan=False):
    # Both gold lines touch the blue disk, so the full-color connected
    # component spans both cues. Neither enclosing rectangle separates them.
    p = np.full((864, 1536, 3), 255, dtype=np.uint8)
    cv2.circle(p, (768, 436), 114, (34, 120, 214), -1)
    for y in (334, 538):
        cv2.line(p, (220, 436), (1300, y), (247, 201, 72), thickness)
    if orphan:
        cv2.rectangle(p, (240, 725), (268, 760), (12, 12, 12), -1)
    image = tmp_path / "scene-1.png"
    Image.fromarray(p).save(image)
    design = {
        "graphics": [
            dict(
                id="body",
                kind="illustration",
                description="Blue disk",
                fill_color="#2278D6",
                beat_id="b1",
            ),
            dict(
                id="path",
                kind="illustration",
                description="Two thin gold rays",
                fill_color="#F7C948",
                beat_id="b2",
            ),
        ],
        "texts": [],
    }
    boxes = [dict(x=418, y=362, width=165, height=285), dict(x=135, y=360, width=725, height=300)]
    regions = [
        dict(
            id=item["id"],
            kind="graphic",
            description=item["description"],
            observed_text="",
            boxes=[box],
            polygons=[],
            pixel_mode="all",
        )
        for item, box in zip(design["graphics"], boxes, strict=True)
    ]
    annotation = dict(artwork_ok=True, artwork_issues=[], regions=regions)
    return image, design, annotation


def test_touching_strokes_separate_without_stealing_the_host(tmp_path):
    image, design, annotation = _diagram(tmp_path)
    raw = image.read_bytes()
    regions = checked_region_selectors(annotation, design)
    proposal, review = mapping._component_review(
        image, regions, tmp_path, design, disputed=False, allow_strokes=True
    )
    assert review.metrics["component_review"] == "chromatic_strokes"
    masks = {r["id"]: pixel_cache.mask(r["mask"]) > 127 for r in proposal}
    pixels = pixel_cache.rgb(image)
    assert masks["path"][pixels[:, :, 0] == 247].all()
    assert masks["body"][pixels[:, :, 0] == 34].all()
    assert not (masks["path"] & masks["body"]).any()
    _, checks = inspect_ownership(image, proposal, tmp_path)
    assert checks["final_source_identity"] and checks["all_source_ink_owned"]
    assert image.read_bytes() == raw


@pytest.mark.parametrize(
    "problem", ["solid", "orphan", "equal_color", "wrong_color", "disputed", "text"]
)
def test_ambiguous_evidence_cannot_bypass_the_selector(tmp_path, problem):
    image, design, annotation = _diagram(
        tmp_path, thickness=45 if problem == "solid" else 5, orphan=problem == "orphan"
    )
    if problem == "equal_color":
        design["graphics"].append(dict(design["graphics"][1], id="second", beat_id="b3"))
        annotation["regions"].append(dict(annotation["regions"][1], id="second"))
    if problem == "wrong_color":
        design["graphics"][1]["fill_color"] = "#63B622"
    regions = checked_region_selectors(annotation, design)
    if problem == "disputed":
        with pytest.raises(PlanError):
            mapping._component_review(
                image, regions, tmp_path, design, disputed=True, allow_strokes=True
            )
        return
    if problem == "text":
        design["texts"] = [dict(id="letter", embedded_in="body", text="A")]
    assert recover_strokes(image, regions, design, tmp_path) is None


def _markers(tmp_path, issue=None):
    p = np.full((600, 1000, 3), 255, np.uint8)
    cv2.rectangle(p, (380, 310), (590, 425), (34, 120, 214), -1)
    # Independent black rings form a cluster at the top of the illustration.
    for x in (450, 470, 490) if issue != "insufficient" else (470,):
        cv2.circle(p, (x, 257), 8, (20, 20, 20), 2)
    for x in (454, 486) if issue != "isolated" else (454,):
        tone = (60, 180, 90) if issue == "color" else (20, 20, 20)
        y = 181 if issue == "distant" else 225
        cv2.circle(p, (x, y), 8, tone, -1 if issue == "shape" else 2)
    regions = [
        dict(
            id="diagram",
            kind="graphic",
            description="Blue surface and markers",
            boxes=[dict(x=360, y=400, width=250, height=325)],
            pixel_mode="all",
        )
    ]
    if issue == "competitor":
        cv2.rectangle(p, (411, 164), (502, 190), (60, 180, 90), -1)
        regions.append(
            dict(regions[0], id="second", boxes=[dict(x=400, y=260, width=120, height=80)])
        )
    design = {"texts": [], "graphics": regions}
    image = tmp_path / "markers.png"
    Image.fromarray(p).save(image)
    return image, regions, design


def test_clipped_marks_need_independent_matching_peers(tmp_path):
    image, regions, design = _markers(tmp_path)
    with pytest.raises(PlanError):
        anchored_component_masks(image, regions, design, tmp_path)
    result = anchored_component_masks(image, regions, design, tmp_path, allow_marks=True)
    assert np.array_equal(
        pixel_cache.mask(result[0]["mask"]) > 127, pixel_cache.rgb(image)[:, :, 0] < 255
    )


@pytest.mark.parametrize(
    "issue", ["color", "shape", "distant", "isolated", "insufficient", "competitor"]
)
def test_clipped_marks_decline_missing_or_ambiguous_evidence(tmp_path, issue):
    image, regions, design = _markers(tmp_path, issue)
    with pytest.raises(PlanError, match="unique majority"):
        anchored_component_masks(image, regions, design, tmp_path, allow_marks=True)
