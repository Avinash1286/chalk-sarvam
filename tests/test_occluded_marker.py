"""A connected moving point needs pixel evidence before skipping a geometry review."""

import cv2
import numpy as np
import pytest
from PIL import Image

from chalk.animation import mapping, pixel_cache
from chalk.animation.ownership import assign, inspect_board
from chalk.animation.selector_evidence import occluded_point


def _track(root):
    rgb = np.full((864, 1536, 3), 255, np.uint8)
    font = cv2.FONT_HERSHEY_SIMPLEX
    width = cv2.getTextSize("TRACK", font, 2, 5)[0][0]
    cv2.putText(rgb, "TRACK", ((1536 - width) // 2, 100), font, 2, (0, 0, 0), 5)
    blue = (131, 179, 225)
    cv2.rectangle(rgb, (230, 315), (565, 600), blue, -1)
    cv2.line(rgb, (565, 450), (1260, 450), blue, 14)
    cv2.circle(rgb, (1260, 450), 29, blue, -1)
    cv2.circle(rgb, (1120, 450), 22, (247, 185, 23), -1)
    path = root / "track.png"
    Image.fromarray(rgb).save(path)
    track = dict(
        id="track",
        kind="illustration",
        beat_id="b1",
        description="A long blue track.",
        fill_color="#83B3E1",
        bounds=dict(x=140, y=340, width=710, height=375),
    )
    marker = dict(
        id="point",
        kind="illustration",
        beat_id="b2",
        description="A small point moving along the track.",
        fill_color="#F7C948",
        bounds=dict(x=712, y=489, width=35, height=64),
    )
    title = dict(
        id="title",
        relative_size="title",
        text="TRACK",
        embedded_in="",
        bounds=dict(x=420, y=45, width=160, height=90),
    )
    design = dict(graphics=[track, marker], texts=[title])
    scene = dict(
        id="s01",
        claims_risk="low",
        heading_layout="center",
        beats=[dict(id="b1", graphic_ids=["track"]), dict(id="b2", graphic_ids=["point"])],
    )
    annotation = dict(
        artwork_ok=True,
        artwork_issues=[],
        regions=[
            dict(
                id=g["id"],
                kind="text" if g is title else "graphic",
                boxes=[g["bounds"].copy()],
                polygons=[],
                pixel_mode="all",
                observed_text=g.get("text", ""),
                description="Measured from the source.",
            )
            for g in (track, marker, title)
        ],
    )
    return path, dict(scene=scene, design=design), annotation


def test_first_selector_resolves_a_point_cutting_a_continuous_stroke(tmp_path, monkeypatch):
    png, board, annotation = _track(tmp_path)
    with monkeypatch.context() as m:
        m.setattr(mapping, "occluded_point", lambda *_: None)
        _, _, baseline = assign(board, png, tmp_path / "baseline", annotation=annotation)
    result = inspect_board(board, png, tmp_path / "measured", annotation=annotation)
    assert result["outcome"] == "ok"
    proof = result["ownership"]
    assert proof["metrics"]["component_review"] == "occluded_point"
    assert proof["metrics"]["text_triage"]["checked"] == 1
    assert proof["all_source_ink_owned"] and proof["final_source_identity"]
    assert proof["mask_hashes"] == baseline["mask_hashes"]
    masks = {r["id"]: pixel_cache.mask(r["mask"]) > 0 for r in result["regions"]}
    assert masks["point"][450, 1120] and masks["point"][450, 1260]
    assert masks["track"][450, 1030] and not masks["point"][450, 1030]


@pytest.mark.parametrize(
    "issue",
    [
        "wrong_color",
        "unrelated_host",
        "misplaced_box",
        "high_risk",
        "connector",
        "polygon",
        "extra_ink",
    ],
)
def test_uncertain_masks_keep_the_normal_review_path(tmp_path, issue):
    png, board, annotation = _track(tmp_path)
    scene, design = board["scene"], board["design"]
    marker = design["graphics"][1]
    if issue == "wrong_color":
        marker["fill_color"] = "#EE00BB"
    if issue == "unrelated_host":
        marker["description"] = "A moving point on another surface."
    if issue == "misplaced_box":
        annotation["regions"][1]["boxes"][0]["x"] = 245
    if issue == "high_risk":
        scene["claims_risk"] = "high"
    if issue == "connector":
        design["graphics"][0]["kind"] = "arrow"
    if issue == "polygon":
        annotation["regions"][1]["polygons"] = [[0, 0, 100, 0, 100, 100]]
    if issue == "extra_ink":
        with Image.open(png) as image:
            pixels = np.array(image)
        cv2.circle(pixels, (1142, 474), 2, (20, 20, 20), -1)
        Image.fromarray(pixels).save(png)
    assert occluded_point(png, scene, design, annotation["regions"], tmp_path) is None


def test_factual_defect_still_spends_the_existing_artwork_review(tmp_path):
    png, board, annotation = _track(tmp_path)
    annotation.update(
        artwork_ok=False, artwork_issues=["ARTWORK: wrong relationship point on the wrong side"]
    )
    result = inspect_board(board, png, tmp_path / "disputed", annotation=annotation)
    assert result["outcome"] == "needs_correction"
    assert result["artwork_feedback"]["findings"][0]["element_id"] == "point"


def test_geometry_alone_never_confirms_a_caption(tmp_path, monkeypatch):
    png, board, annotation = _track(tmp_path)
    monkeypatch.setattr(mapping, "triage_text", lambda *_: None)
    result = inspect_board(board, png, tmp_path / "unreadable", annotation=annotation)
    assert result["outcome"] == "needs_selector"
