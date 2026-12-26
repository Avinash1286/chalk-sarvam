import cv2
import numpy as np
import pytest

from chalk import lettering
from chalk.animation import source_content
from chalk.run import RunError


def _white():
    return np.full((480, 840, 3), 255, np.uint8)


def _letters(text, position, size, weight):
    return cv2.putText(
        _white(), text, position, cv2.FONT_HERSHEY_SIMPLEX, size, (0, 0, 0), weight, cv2.LINE_AA
    )


def test_local_recognizer_preserves_exact_letters_and_excludes_graphics():
    layers = {
        "Sound Waves": _letters("Sound Waves", (140, 65), 1.65, 4),
        "Echo": _letters("echo", (124, 178), 1.1, 3),
        "stage": _letters("stage", (560, 160), 1.3, 3),
    }
    rgb = np.minimum.reduce(list(layers.values()))
    cv2.arrowedLine(rgb, (75, 187), (303, 187), (252, 143, 2), 6, cv2.LINE_AA)
    cv2.line(rgb, (500, 180), (710, 180), (0, 0, 0), 3, cv2.LINE_AA)
    cv2.circle(rgb, (394, 330), 98, (0, 0, 0), 4, cv2.LINE_AA)
    original = rgb.copy()
    detected = lettering.locate_text(rgb, "Sound Waves", ["Echo", "missing"])
    assert detected[0][0] == "Sound Waves"
    # OCR reports confident unplanned lettering as well, without inventing missing labels.
    assert len(detected) == len(layers) and dict(detected).keys() == layers.keys()
    for text, mask in detected:
        assert mask.dtype == bool and mask.shape == rgb.shape[:2]
        np.testing.assert_array_equal(mask, source_content(layers[text]))
    np.testing.assert_array_equal(rgb, original)


def test_diacritics_stay_with_their_rows_and_ocr_noise_is_filtered(monkeypatch):
    title = _letters("Inside", (160, 65), 1.8, 4)
    label = _letters("limit", (340, 208), 1.2, 3)
    rgb = np.minimum.reduce([title, label, _letters("extra", (280, 312), 1.2, 3)])

    def read(crops):
        assert len(crops) == 3
        return [("lnside", 0.94), ("??", 0.3), ("limit", 0.99)]

    monkeypatch.setattr(lettering, "_recognize", read)
    found = lettering.locate_text(rgb, "Inside", ["limit"])
    assert [text for text, _ in found] == ["Inside", "limit"]
    np.testing.assert_array_equal(found[0][1], source_content(title))
    np.testing.assert_array_equal(found[1][1], source_content(label))


def test_blank_or_colored_art_has_no_lettering(monkeypatch):
    rgb = _white()
    cv2.circle(rgb, (325, 93), 55, (2, 105, 124), -1)
    cv2.line(rgb, (70, 400), (800, 400), (0, 0, 0), 3)
    monkeypatch.setattr(lettering, "_recognize", None)
    assert lettering.locate_text(rgb, None, ["Unknown"]) == []


def test_centered_descender_clears_drawing_without_overpainting():
    from chalk.regions import _move_heading

    board = np.full((100, 200, 3), 255, np.uint8)
    title = np.zeros((100, 200), bool)
    title[10:31, 60:100] = True
    board[title] = [21, 22, 23]
    board[30:, 100:] = [120, 180, 240]
    art = board[30:, 100:].copy()
    assert _move_heading(board, title) == 20
    assert title[9:30, 80:120].all()
    assert (board[title] == [21, 22, 23]).all()
    assert (board[30:, 100:] == art).all()


def test_no_heading_space_preserves_every_pixel():
    from chalk.regions import _move_heading

    board = np.full((100, 200, 3), 255, np.uint8)
    title = np.zeros((100, 200), bool)
    title[10:31, 60:100] = True
    board[title] = 0
    board[:, 100:] = [120, 180, 240]
    original = board.copy()
    with pytest.raises(RunError, match="cover a drawing"):
        _move_heading(board, title)
    assert np.array_equal(board, original)
    assert title[10:31, 60:100].all()
