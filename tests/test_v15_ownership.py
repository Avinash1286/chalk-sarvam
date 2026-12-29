"""Exercise the active board-to-render bridge at source and output resolution."""

from hashlib import sha256

import cv2
import numpy as np
import pytest
from PIL import Image

from chalk.animation.annotation import PaintedTextMismatch, checked_region_selectors
from chalk.animation.image_scene import ImageSceneRenderer
from chalk.animation.mapping import _findings, render_layout
from chalk.animation.ownership import assign, inspect_board
from chalk.storyboard.core import PlanError


def _dot(work, *, shift=0):
    image = np.full((864, 1536, 3), 255, dtype=np.uint8)
    font = cv2.FONT_HERSHEY_SIMPLEX
    w = cv2.getTextSize("DOT", font, 2, 5)[0][0]
    cv2.putText(image, "DOT", ((1536 - w) // 2 + shift, 100), font, 2, (0, 0, 0), 5)
    cv2.circle(image, (768, 432), 100, (20, 170, 220), -1)
    png = work / "source.png"
    Image.fromarray(image).save(png)
    title = dict(
        id="title",
        text="DOT",
        relative_size="title",
        embedded_in="",
        bounds=dict(x=200, y=0, width=600, height=200),
    )
    dot = dict(
        id="dot",
        kind="illustration",
        description="Blue dot",
        fill_color="#14AADC",
        bounds=dict(x=300, y=300, width=400, height=400),
    )
    board = dict(
        scene=dict(
            id="s01",
            heading_layout="center",
            claims_risk="low",
            beats=[dict(id="b1", graphic_ids=["dot"])],
        ),
        design=dict(texts=[title], graphics=[dot]),
    )
    return board, png


def _measured(board, *, text="DOT", notes=()):
    design = board["design"]
    return dict(
        artwork_ok=not notes,
        artwork_issues=list(notes),
        regions=[
            dict(
                id=item["id"],
                kind=kind,
                boxes=[item["bounds"]],
                polygons=[],
                pixel_mode="all",
                description="Measured ink",
                observed_text=value,
            )
            for kind, item, value in [
                ("text", design["texts"][0], text),
                ("graphic", design["graphics"][0], ""),
            ]
        ],
    )


@pytest.mark.parametrize("shift", [0, 140])
def test_local_measurement_keeps_the_png_and_reports_actual_title_offset(tmp_path, shift):
    board, png = _dot(tmp_path, shift=shift)
    raw = png.read_bytes()
    result = inspect_board(board, png, tmp_path / "preflight")
    assert result["outcome"] == "ok"
    evidence = result["ownership"]
    assert evidence["method"] == "local"
    assert evidence["source_sha256"] == sha256(raw).hexdigest()
    assert evidence["all_source_ink_owned"] and evidence["final_source_identity"]
    assert evidence["heading_placement"]["passed"] == (shift == 0)
    assert bool(evidence["warnings"]) == (shift != 0)
    assert result["png"].read_bytes() == png.read_bytes() == raw


@pytest.mark.parametrize("response", ["confirmed", "missing", "invalid", "overlap"])
def test_selector_and_exhaustion_keep_original_pixels_on_real_cues(tmp_path, response):
    board, png = _dot(tmp_path)
    board["scene"]["claims_risk"] = "high"
    first = inspect_board(board, png, tmp_path / "preflight")
    assert first["outcome"] == "needs_selector"
    assert first["selector_input"]["source_ink_geometry"]["total_components"]
    annotation = _measured(board)
    if response == "invalid":
        annotation = {}
    elif response == "missing":
        annotation = None
    elif response == "overlap":
        annotation = _measured(board, notes=["OWNERSHIP: cannot separate title and drawing"])
        annotation["regions"][0]["boxes"] = [dict(x=200, y=0, width=600, height=900)]
    root = tmp_path / "render"
    image, regions, evidence = assign(board, png, root, annotation=annotation)
    assert image.read_bytes() == png.read_bytes()
    if response == "confirmed":
        assert evidence["method"] == "selector"
    else:
        assert evidence["method"] == "best_effort"
        assert evidence["warnings"] and not evidence["metrics"]["omitted_ids"]
    assert evidence["final_source_identity"] and evidence["all_source_ink_owned"]
    assert not evidence["overlapping_ink"]
    events = [
        dict(region_id="title", action="show", start_frame=2, end_frame=2),
        dict(region_id="dot", action="reveal", start_frame=7, end_frame=20),
    ]
    rendered = ImageSceneRenderer(
        dict(image=str(image), regions=regions, frame_count=23), events, 1920, 1080, 25, root
    )
    assert (rendered.render_rgb(1) == 255).all()
    assert (rendered.timing[rendered.masks["title"]] == 2).all()
    assert (rendered.render_rgb(2)[rendered.masks["dot"]] == 255).all()
    assert len(np.unique(rendered.timing[rendered.masks["dot"]])) > 1
    assert np.array_equal(rendered.render_rgb(22), rendered.source)


@pytest.mark.parametrize(
    "expected, observed",
    [("\u0958लम", "क\u093cलम"), ("Café", "Cafe\u0301")],
)
def test_equivalent_lettering_needs_no_correction(tmp_path, expected, observed):
    board, _ = _dot(tmp_path)
    design = board["design"]
    design["texts"][0]["text"] = expected
    annotation = _measured(board, text=observed)
    assert _findings(annotation, design) == []
    assert checked_region_selectors(annotation, design)[0]["id"] == "title"
    assert annotation["regions"][0]["observed_text"] == observed
    assert design["texts"][0]["text"] == expected


@pytest.mark.parametrize("expected, observed", [("क़लम", "कलम"), ("CO₂", "CO2"), ("pH", "PH")])
def test_meaningful_lettering_differences_still_require_correction(tmp_path, expected, observed):
    board, _ = _dot(tmp_path)
    design = board["design"]
    design["texts"][0]["text"] = expected
    annotation = _measured(board, text=observed, notes=["ARTWORK: title misspelled"])
    with pytest.raises(PaintedTextMismatch):
        checked_region_selectors(annotation, design)
    assert _findings(annotation, design) == [
        dict(element_id="title", observed=observed, expected=expected)
    ]


def test_correction_budget_and_restored_ids(tmp_path):
    board, png = _dot(tmp_path)
    disputed = _measured(board, text="D0T", notes=["ARTWORK: title reads D0T"])
    turn = inspect_board(board, png, tmp_path / "verify", annotation=disputed)
    assert turn["outcome"] == "needs_correction"
    feedback = turn["artwork_feedback"]
    assert [f["element_id"] for f in feedback["findings"]] == ["title"]
    corrected = inspect_board(
        board, png, tmp_path / "corrected", revision=1, artwork_feedback=feedback
    )
    assert corrected["outcome"] == "needs_selector"
    assert corrected["selector_input"]["restored_ids"] == ["title"]
    _, _, evidence = assign(
        board, png, tmp_path / "encode", annotation=disputed, artwork_feedback=feedback
    )
    assert evidence["method"] == "best_effort"
    assert evidence["metrics"]["artwork_findings"] == feedback["findings"]


def test_missing_endpoint_is_never_a_phantom_dependency(tmp_path):
    board, png = _dot(tmp_path)
    item = board["design"]["graphics"][0]
    board["design"]["graphics"].append(
        dict(item, id="other", bounds=dict(x=50, y=670, width=70, height=70))
    )
    item.update(kind="arrow", source_id="other", destination_id="title")
    board["scene"]["beats"][0]["graphic_ids"] = ["other", "dot"]
    _, regions, evidence = assign(board, png, tmp_path / "encode", annotation=_measured(board))
    assert evidence["metrics"]["omitted_ids"] == ["other"]
    scene, design = render_layout(board, regions, evidence)
    assert scene["beats"][0]["graphic_ids"] == ["dot"]
    assert design["graphics"][0]["kind"] == "leader_line"
    assert item["kind"] == "arrow"


@pytest.mark.parametrize("defect", ["blank", "transparent", "malicious_id", "Wrong size"])
def test_cannot_make_empty_or_invalid_pixels_playable(tmp_path, defect):
    board, png = _dot(tmp_path)
    if defect == "malicious_id":
        board["design"]["graphics"][0]["id"] = "../bad"
    elif defect == "Wrong size":
        Image.new("RGB", (765, 430), "white").save(png)
    else:
        Image.new("RGBA", (1536, 864), "white" if defect == "blank" else (0, 0, 0, 125)).save(png)
    with pytest.raises(PlanError):
        assign(board, png, tmp_path / "encode")


def test_indic_locations_guide_measurement_without_making_ocr_claims(tmp_path, monkeypatch):
    from chalk.animation import text_triage

    board, png = _dot(tmp_path)
    board["design"]["texts"][0]["text"] = "बिंदु"
    board["scene"]["claims_risk"] = "high"

    def locate(rgb, title, names, *, guided):
        assert title == "बिंदु" and names == [] and guided
        return [(title, rgb.max(axis=2) < 128)]

    monkeypatch.setattr(text_triage, "locate_text", locate)
    monkeypatch.setattr(text_triage, "_recognizer", lambda: pytest.fail("No Latin OCR"))
    inspected = inspect_board(board, png, tmp_path / "preflight")
    assert inspected["outcome"] == "needs_selector"
    landmarks = inspected["selector_input"]["caption_landmarks"]
    assert landmarks["verify_visually"] == ["title"]
    assert landmarks["measured_lines"][0]["candidate"] == "title"
    assert "observed_text" not in landmarks["measured_lines"][0]
    _, _, evidence = assign(board, png, tmp_path / "encode")
    assert evidence["all_source_ink_owned"] and evidence["final_source_identity"]


def test_uncertain_rectangle_requests_a_scoped_measurement_instead_of_a_redraw(tmp_path):
    board, png = _dot(tmp_path)
    annotation = _measured(board)
    annotation["regions"][0]["boxes"] = [dict(x=40, y=45, width=40, height=20)]
    result = inspect_board(board, png, tmp_path / "preflight", annotation=annotation)
    assert result["outcome"] == "needs_selector"
    evidence = result["selector_input"]
    assert evidence["previous_annotation"] == annotation
    assert evidence["ownership_diagnostics"] and evidence["validation_feedback"]
    assert evidence["renderer_ink_bands"] and evidence["source_ink_geometry"]
    assert "artwork_feedback" not in result


def test_spent_selector_does_not_produce_another_review_request(tmp_path, monkeypatch):
    from chalk.animation import mapping

    board, png = _dot(tmp_path)
    board["scene"]["claims_risk"] = "high"
    monkeypatch.setattr(mapping, "selector_context", lambda *_: pytest.fail("No more requests"))
    _, _, proof = assign(board, png, tmp_path / "encode", selector_attempted=True)
    assert proof["method"] == "best_effort"
    assert proof["final_source_identity"]
