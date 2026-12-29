import cv2
import numpy as np
import pytest

from chalk.animation import formula_recovery as recovery


@pytest.mark.parametrize("second", ["two quarters", "two quartes", "two quarters!"])
def test_confirm_single_caption_from_both_margins(monkeypatch, second):
    image = np.full((40, 200, 3), 255, np.uint8)
    cv2.putText(image, "two quarters", (5, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 2)
    monkeypatch.setattr(recovery, "_recognizer", lambda: None)

    def read(_, rows, retry):
        assert rows[1][0].shape[0] < 40
        yield 1, second if retry else "two quarters", 0.99

    monkeypatch.setattr(recovery, "_read", read)
    verified = recovery._verify_rows(image, {1: (0, 0, 200, 40)}, {1: {"text": "two quarters"}})
    assert verified == (second == "two quarters")


@pytest.mark.parametrize("source", ["bar", "other"])
def test_span_requires_a_matching_source_and_leader(source):
    stats = np.array(
        [[0] * 5, [10, 10, 300, 100, 20000], [155, 135, 16, 45, 220], [12, 115, 296, 15, 450]]
    )
    assigned = np.array([0, 1, 2, 0])
    matched = recovery._detached_guides(
        stats,
        assigned,
        [1, 2],
        {1: dict(id="bar"), 2: dict(id="link", source_id=source)},
        {1: (10, 10, 310, 110), 2: (140, 112, 180, 184)},
    )
    assert matched == (source == "bar")
    assert assigned[-1] == (1 if matched else 0)


@pytest.mark.parametrize("illustration", ["dashed marks", "plain rectangle"])
def test_clipped_guide_requires_parallel_marks_and_an_explicit_instruction(illustration):
    stats = np.array(
        [
            [0] * 5,
            [20, 50, 240, 90, 2000],
            [24, 20, 4, 11, 42],
            [112, 20, 4, 10, 36],
            [244, 20, 5, 10, 41],
        ]
    )
    assigned = np.array([0, 1, 1, 1, 0])
    matched = recovery._detached_guides(
        stats, assigned, [1], {1: dict(id="g1", description=illustration)}, {1: (20, 10, 225, 145)}
    )
    assert matched == ("dashed" in illustration)
    assert assigned[-1] == int(matched)
