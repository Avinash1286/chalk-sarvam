import cv2
import numpy as np
import pytest

from chalk import lettering
from chalk.animation import source_content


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


def test_dot_below_first_line_does_not_fuse_wrapped_rows():
    top = _letters("scattered", (120, 210), 1.2, 3)
    bottom = _letters("blue light", (118, 244), 1.2, 3)
    board = np.minimum(top, bottom)
    phrase = "scattered blue light"
    [(name, mask)] = lettering.locate_text(board, None, [phrase])
    assert name == phrase
    np.testing.assert_array_equal(mask, source_content(board))


def test_punctuation_below_heading_remains_part_of_title():
    board = _letters("Why Blue?", (100, 90), 1.7, 4)
    [(name, mask)] = lettering.locate_text(board, "Why Blue?", [])
    assert name == "Why Blue?"
    np.testing.assert_array_equal(mask, source_content(board))


def test_two_planned_labels_in_one_row_have_independent_native_masks():
    effort = _letters("effort", (120, 210), 1.2, 3)
    rise = _letters("rise", (243, 210), 1.2, 3)
    board = np.minimum(effort, rise)
    assert len(lettering._candidates(board)[1]) == 1
    labels = dict(lettering.locate_text(board, None, ["effort", "rise"]))
    assert labels.keys() == {"effort", "rise"}
    np.testing.assert_array_equal(labels["effort"], source_content(effort))
    np.testing.assert_array_equal(labels["rise"], source_content(rise))
    [(name, both)] = lettering.locate_text(board, None, ["effort rise"])
    assert name == "effort rise"
    np.testing.assert_array_equal(both, source_content(board))


def test_separate_objects_are_not_joined_into_a_missing_label():
    first = _letters("scattered", (120, 210), 1.2, 3)
    second = _letters("blue light", (540, 248), 1.2, 3)
    board = np.minimum(first, second)
    labels = dict(lettering.locate_text(board, None, ["scattered blue light"]))
    assert labels.keys() == {"scattered", "blue light"}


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


@pytest.mark.parametrize("art", [[120, 180, 240], [246, 250, 253]])
def test_no_heading_space_preserves_every_pixel(art):
    from chalk.regions import _move_heading

    board = np.full((100, 200, 3), 255, np.uint8)
    title = np.zeros((100, 200), bool)
    title[10:31, 60:100] = True
    board[title] = 0
    board[:, 100:] = art
    original = board.copy()
    original_title = title.copy()
    assert _move_heading(board, title) == 0
    np.testing.assert_array_equal(board, original)
    np.testing.assert_array_equal(title, original_title)


def test_centering_would_clip_faint_letter_edge():
    from chalk.regions import _move_heading

    board = np.full((100, 200, 3), 255, np.uint8)
    title = np.zeros((100, 200), bool)
    title[10:31, :200] = True
    board[title] = 0
    board[10:31, 197:] = 205
    original = board.copy()
    original_title = title.copy()
    assert _move_heading(board, title) == 0
    np.testing.assert_array_equal(board, original)
    np.testing.assert_array_equal(title, original_title)


def test_title_suffix_cannot_steal_the_entire_heading_cue():
    def detection(text, x, y, width):
        return (text, 0.98), (y, x, None, np.ones((80, width), bool))

    lines = [detection("and Scattered Rays", 520, 33, 680), detection("Sun", 355, 35, 138)]
    assert lettering._heading_fragments(lines, "Sun and Scattered Rays", 864) == {0, 1}
    lines[1] = detection("Sun", 355, 130, 138)
    assert not lettering._heading_fragments(lines, "Sun and Scattered Rays", 864)
