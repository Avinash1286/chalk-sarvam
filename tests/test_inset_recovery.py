"""Detached captions can be assigned independently of the panel's outline."""

import numpy as np
import pytest
from PIL import Image, ImageDraw

from chalk.animation import contact_recovery as recovery


def _panel(tmp_path, monkeypatch, *, shared=False):
    path = tmp_path / "board.png"
    board = Image.new("RGB", (300, 200), "white")
    draw = ImageDraw.Draw(board)
    draw.rectangle((40, 30, 260, 174), outline="black", width=3)
    draw.rectangle((85, 70, 91, 121), fill="black")
    draw.rectangle((143, 70, 150, 121), fill="black")
    if shared:
        draw.rectangle((116, 70, 128, 115), fill="red")
    board.save(path)
    design = {
        "graphics": [{"id": "card", "kind": "illustration"}],
        "texts": [{"id": "label", "embedded_in": "card"}],
    }
    regions = [
        dict(
            id="card",
            kind="graphic",
            description="card",
            boxes=[dict(x=80, y=90, width=830, height=840)],
        ),
        dict(
            id="label",
            kind="text",
            description="label",
            boxes=[dict(x=278, y=340, width=210, height=280)],
        ),
    ]

    def known_rows(rgb, labels, stats, boxes, texts, assigned):
        assigned[labels[90, 87]] = assigned[labels[90, 145]] = texts[0]
        return True

    monkeypatch.setattr(recovery, "_captions_in_rows", known_rows)
    return path, regions, design


def test_complete_ink_inside_measured_panel(tmp_path, monkeypatch):
    path, regions, design = _panel(tmp_path, monkeypatch)
    masks = recovery.recover_insets(path, regions, design, tmp_path)
    assert masks
    card, text = [np.asarray(Image.open(m["mask"])) > 0 for m in masks]
    assert (card ^ text).all()
    assert card[30, 100] and text[80, 86] and text[121, 150]


@pytest.mark.parametrize("case", ["wrong_host", "clipped", "shared", "declined"])
def test_unverified_panel_letters_keep_normal_measurement(tmp_path, monkeypatch, case):
    path, regions, design = _panel(tmp_path, monkeypatch, shared=case == "shared")
    if case == "wrong_host":
        design["texts"][0]["embedded_in"] = "other"
    elif case == "clipped":
        regions[0]["boxes"][0].update(x=300, width=610)
    elif case == "declined":
        monkeypatch.setattr(recovery, "_captions_in_rows", lambda *args: False)
    assert recovery.recover_insets(path, regions, design, tmp_path) is None
