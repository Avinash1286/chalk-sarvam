from copy import deepcopy

import cv2
import numpy as np
import pytest

from chalk.animation import label_recovery as labels


def _panel():
    image = np.full((140, 310, 3), (255, 201, 66), np.uint8)
    cv2.rectangle(image, (2, 2), (307, 137), (0, 0, 0), 3)
    for x, digits in [(24, "12"), (166, "24")]:
        for y, digit in zip((54, 113), digits, strict=True):
            cv2.putText(image, digit, (x + 9, y), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (0, 0, 0), 4)
        cv2.rectangle(image, (x, 64), (x + 51, 70), (0, 0, 0), -1)
    for y in (56, 72):
        cv2.rectangle(image, (102, y), (138, y + 5), (0, 0, 0), -1)
    cv2.putText(image, "?", (239, 92), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 5)
    return image


def _case(monkeypatch, reads=("1224?", "1224?")):
    image = _panel()
    monkeypatch.setattr(labels.pixel_cache, "rgb", lambda _: image)
    monkeypatch.setattr(labels, "_recognizer", lambda: None)
    monkeypatch.setattr(labels, "caption_landmarks", lambda *_: {})

    def read(_, rows, retry=False):
        for key, token in zip(rows, reads[retry], strict=False):
            yield key, token, 0.99

    monkeypatch.setattr(labels, "_read", read)
    host = dict(
        id="panel", kind="graphic", boxes=[dict(x=0, y=0, width=1000, height=1000)], polygons=[]
    )
    label = dict(
        id="eq",
        kind="text",
        boxes=[dict(x=180, y=180, width=300, height=300)],
        polygons=[],
        observed_text="1/2 = 2/4 ?",
    )
    annotation = dict(regions=[host, label], artwork_ok=True, artwork_issues=[])
    design = dict(texts=[dict(id="eq", text="1/2 = 2/4?", embedded_in="panel")])
    return image, annotation, design


def test_stacked_formula_recovers_one_complete_box_without_mutating_selector(monkeypatch):
    _, annotation, design = _case(monkeypatch)
    before = deepcopy(annotation)
    revised = labels.recover_labels(None, annotation, design)
    assert annotation == before
    assert revised["regions"][0] == before["regions"][0]
    eq = revised["regions"][1]
    assert eq["observed_text"] == "1/2 = 2/4?"
    box = eq["boxes"][0]
    assert 0 < box["x"] < 85 and 850 < box["x"] + box["width"] < 1000
    assert 0 < box["y"] < 180 and 800 < box["y"] + box["height"] < 1000


@pytest.mark.parametrize("wrong", ["1225?", "1224!", "1224"])
def test_disputed_glyph_keeps_review(monkeypatch, wrong):
    _, annotation, design = _case(monkeypatch, ("1224?", wrong))
    assert labels.recover_labels(None, annotation, design) is annotation


@pytest.mark.parametrize("defect", ["equals", "bar", "extra", "reported", "mismatch"])
def test_ambiguous_formulas_keep_review(monkeypatch, defect):
    image, annotation, design = _case(monkeypatch)
    if defect == "equals":
        image[55:64, 96:142] = 255
    elif defect == "bar":
        image[64:71, 24:76] = 255
    elif defect == "extra":
        image[110:120, 280:290] = 0
    elif defect == "reported":
        annotation["artwork_issues"] = ["ARTWORK: damaged label"]
    elif defect == "mismatch":
        annotation["regions"][1]["observed_text"] = "1/2 = 2/5?"
    assert labels.recover_labels(None, annotation, design) is annotation


@pytest.mark.parametrize("missing_stroke", [False, True])
def test_standalone_sum_extends_to_denominator_only_with_a_real_plus(monkeypatch, missing_stroke):
    image, annotation, design = _case(monkeypatch, ("12+24?", "12+24?"))
    image[:, :8] = image[:, -8:] = image[:8] = image[-8:] = 255
    image[42:94, 97:144] = 255
    image[64:70, 101:139] = 0
    if not missing_stroke:
        image[48:86, 117:123] = 0
    label = annotation["regions"][1]
    label.update(observed_text="1/2 + 2/4 ?", boxes=[dict(x=40, y=100, width=900, height=500)])
    annotation["regions"] = [label]
    design["texts"][0].update(text="1/2 + 2/4?", embedded_in="")
    revised = labels.recover_labels(None, annotation, design)
    if missing_stroke:
        assert revised is annotation
    else:
        box = revised["regions"][0]["boxes"][0]
        assert box["y"] + box["height"] > 800


@pytest.mark.parametrize("reverse", [False, True])
def test_diagonal_operator_must_rise_left_to_right(monkeypatch, reverse):
    _case(monkeypatch, ("1/4", "1/4"))
    patch = np.full((80, 110, 3), 255, np.uint8)
    patch[12:42, 17:25] = 0
    patch[35:65, 83:95] = 0
    left, right = (12, 66) if reverse else (66, 12)
    cv2.line(patch, (40, left), (68, right), (0, 0, 0), 4)
    result = labels._fraction_box(patch, "1/4", framed=False)
    assert (result is None) == reverse


@pytest.mark.parametrize("second", ["target", "incorrect", "source"])
def test_duplicate_selector_requires_agreement_on_both_rows(monkeypatch, second):
    image = np.full((100, 200, 3), 255, np.uint8)
    for top in (16, 48):
        image[top : top + 24, 50:70] = 0
        image[top : top + 24, 130:150] = 0
    monkeypatch.setattr(labels.pixel_cache, "rgb", lambda _: image)
    monkeypatch.setattr(labels, "_recognizer", lambda: None)
    monkeypatch.setattr(labels, "caption_landmarks", lambda *_: {})
    lines = [
        dict(px=(50, 16, 150, 40), count=2, cids=[1, 2]),
        dict(px=(50, 48, 150, 72), count=2, cids=[3, 4]),
    ]
    monkeypatch.setattr(labels, "_detect_text_lines_cv", lambda *_: lines)

    def read(_, rows, retry=False):
        for bounds in rows:
            name = "source" if bounds[1] == 16 else (second if retry else "target")
            yield bounds, name, 0.99

    monkeypatch.setattr(labels, "_read", read)
    regions = [
        dict(
            id=name,
            kind="text",
            boxes=[dict(x=250, y=480, width=500, height=240)],
            polygons=[],
            observed_text=name,
        )
        for name in ("target", "source")
    ]
    annotation = dict(regions=regions, artwork_ok=True, artwork_issues=[])
    design = dict(texts=[dict(id=name, text=name) for name in ("target", "source")])
    result = labels.recover_labels(None, annotation, design)
    if second == "target":
        assert [r["boxes"][0]["y"] for r in result["regions"]] == [480, 160]
    else:
        assert result is annotation
