"""Detached marks must agree with the measured shape and its declared role."""

import numpy as np
import pytest

from chalk.animation import text_triage
from chalk.animation.mark_recovery import _detached_marks


def _proposal(parts, description, *, overlap=False):
    stats = np.array([[0] * 5, [12, 12, 29, 20, 210], [150, 20, 50, 25, 1200], *parts])
    assigned = np.array([0, 1, 2] + [0] * len(parts), dtype=np.uint16)
    other = (10, 30, 60, 49) if overlap else (140, 10, 205, 70)
    boxes = {1: (10, 10, 60, 40), 2: other}
    items = {1: dict(description=description), 2: dict(description="plain solid object")}
    return _detached_marks(stats, assigned, boxes, [1, 2], items), assigned.tolist()


def test_single_remote_dot_requires_matching_punctuation():
    dot = [[22, 36, 8, 8, 50]]
    assert _proposal(dot, "Black question mark") == (True, [0, 1, 2, 1])
    assert not _proposal(dot, "abstract shape")[0]
    assert not _proposal(dot, "question mark", overlap=True)[0]
    assert not _proposal(dot + [[38, 36, 9, 9, 52]], "question mark")[0]


@pytest.mark.parametrize("mistake", ["none", "slash", "wrong", "uncertain", "absent"])
def test_isolated_numerator_needs_geometry_and_both_digit_reads(monkeypatch, mistake):
    image = np.full((32, 64, 3), 255, dtype=np.uint8)
    image[1:30, 1:4] = image[1:30, 59:62] = 0
    if mistake != "absent":
        image[3:15, 10:14] = 0
    image[17:30, 43:52] = 0
    for y in range(1, 30):
        x = 17 + y // 2 if mistake == "slash" else 32 - y // 2
        image[y, x : x + 2] = 0

    def read(recognizer, rows, retry):
        for key, glyph in zip(
            rows, ("3" if mistake == "wrong" and retry else "1", "2"), strict=True
        ):
            yield key, glyph, 0.87 if mistake == "uncertain" else 0.99

    monkeypatch.setattr(text_triage, "_read", read)
    assert text_triage._verified_numerator(image, "half (1/2)", "half (/2)", object()) is (
        mistake == "none"
    )
    assert not text_triage._verified_numerator(image, "half (1/2)", "half (4/2)", object())


@pytest.mark.parametrize("delta,expected", [(0, True), (10, False)])
def test_equal_sign_needs_two_matching_horizontal_strokes(delta, expected):
    strokes = [[15, 42, 24, 5, 110], [15 + delta, 49, 24, 5, 110]]
    ok, assignment = _proposal(strokes, "comparison with an equals sign")
    assert ok is expected
    assert assignment[-2:] == ([1, 1] if expected else [0, 0])


def test_dashed_path_stops_at_a_gap_or_foreign_mark():
    parts = [[x, 30, 8, 3, 21] for x in (10, 21, 32, 43, 54, 65)]
    boxes = {1: (3, 10, 53, 60)}
    for kind, last, valid in (
        ("dashed loop", 65, True),
        ("dashed loop", 75, False),
        ("loop", 65, False),
    ):
        parts[-1][0] = last
        assigned = np.array([0, 1, 1, 1, 1, 0, 0])
        ok = _detached_marks(
            np.array([[0] * 5, *parts]), assigned, boxes, [1], {1: dict(description=kind)}
        )
        assert ok is valid
        assert list(assigned[-2:]) == ([1, 1] if valid else [0, 0])


@pytest.mark.parametrize("problem", ["none", "typo", "disagree", "low", "no_gap"])
def test_letter_omission_checks_actual_word_in_both_margins(monkeypatch, problem):
    image = np.full((30, 108, 3), 255, dtype=np.uint8)
    image[:, :39] = image[:, 61:] = 0
    if problem == "no_gap":
        image[:, 39:61] = 0

    def read(recognizer, rows, retry):
        assert rows["word"][0].shape[1] == 47
        typo = problem == "typo" or problem == "disagree" and retry
        yield "word", "panet" if typo else "planet", 0.89 if problem == "low" else 0.99

    monkeypatch.setattr(text_triage, "_read", read)
    check = text_triage._verified_omission
    assert check(image, "the planet", "the panet", object()) is (problem == "none")
    assert not check(image, "the planet", "the plonet", object())
    assert not check(image, "the planet", "the plnt", object())
    assert not check(image, "2 planets", " planets", object())
