"""Fallback grouping of a joined-up word beside a detected letter row."""

import numpy as np
import pytest

from chalk.animation import text_triage as triage


@pytest.mark.parametrize(
    "case",
    [
        "match",
        "suffix",
        "conflicting",
        "uncertain",
        "color",
        "ambiguous",
        "embedded",
        "error",
        "distant",
    ],
)
def test_only_confirmed_adjacent_words_follow_the_exact_text_cue(monkeypatch, case):
    rgb = np.full((90, 240, 3), 255, dtype=np.uint8)
    rgb[20:50, 10:75] = (40, 90, 250) if case == "color" else 0
    rgb[20:50, 85:125] = 0
    # One fused handwritten word, then two glyph groups on its right.
    stats = np.array(
        [
            [0, 0, 240, 90, 0],
            [10, 55 if case == "distant" else 20, 65, 30, 400],
            [85, 20, 20, 30, 180],
            [105, 20, 20, 30, 180],
        ],
        dtype=np.int32,
    )
    lines = [{"px": (85, 20, 125, 50), "count": 2, "cids": [2, 3]}]
    captions = [
        dict(id="label", text="carbon dioxide", embedded_in="picture" if case == "embedded" else "")
    ]
    if case == "ambiguous":
        captions.append(dict(id="other", text="carbon dioxide"))
    monkeypatch.setattr(triage, "_recognizer", lambda: object())

    def readings(_, rows, retry=False):
        if case == "error":
            raise ValueError("OCR unavailable")
        for row in rows:
            text = (
                "dioxide"
                if case == "suffix" or (case == "conflicting" and retry)
                else "carbon dioxide"
            )
            yield row, text, 0.88 if case == "uncertain" else 0.98

    monkeypatch.setattr(triage, "_read", readings)
    result = triage.joined_caption_rows(rgb, lines, stats, captions)
    assert result == ({1: "label", 2: "label", 3: "label"} if case == "match" else {})


@pytest.mark.parametrize(
    "ocr_text,last_top,last_h,expected",
    [
        ("CO2", 38, 23, "gas"),
        ("CO2", 20, 25, None),
        ("CO2", 20, 35, None),
        ("C02", 38, 23, None),
        ("CO²", 38, 23, None),
    ],
)
def test_busy_row_only_restores_a_flattened_digit_with_visible_subscript_evidence(
    monkeypatch, ocr_text, last_top, last_h, expected
):
    rgb = np.full((80, 110, 3), 255, dtype=np.uint8)
    stats = np.array(
        [
            [0, 0, 110, 80, 0],
            [1, 20, 24, 35, 420],
            [26, 20, 27, 35, 535],
            [53, last_top, 17, last_h, 254],
        ],
        dtype=np.int32,
    )
    row = {"px": (1, 20, 70, 61), "count": 3, "cids": [1, 2, 3]}
    monkeypatch.setattr(triage, "_recognizer", lambda: object())

    def readings(_, rows, retry=False):
        for bounds in rows:
            yield bounds, ocr_text, 0.95

    monkeypatch.setattr(triage, "_read", readings)
    captions = [dict(id="gas", text="CO₂")]
    assert triage.joined_caption_rows(rgb, [row], stats, captions) == {}
    result = triage.joined_caption_rows(rgb, [row], stats, captions, disputed=[row])
    assert result == ({1: expected, 2: expected, 3: expected} if expected else {})


def test_disputed_silhouette_belongs_to_its_measured_outline_without_stealing_text():
    from chalk.animation.exhausted_mapping import _keep_intact_art

    labels = np.zeros((100, 100), dtype=np.int32)
    labels[10:70, 35:55] = 1
    stats = np.array([[0, 0, 100, 100, 8800], [35, 10, 20, 60, 1200]], dtype=np.int32)
    regions = [
        {"id": "object", "boxes": [dict(x=350, y=100, width=200, height=600)]},
        {"id": "leader", "boxes": [dict(x=100, y=300, width=700, height=80)]},
        {"id": "label", "boxes": [dict(x=350, y=300, width=200, height=80)]},
    ]
    owners = labels.astype(np.uint16)
    owners[30:38, 35:55] = 2
    for competing in (2, 3):
        original = owners.copy()
        original[30:38, 35:55] = competing
        test = original.copy()
        _keep_intact_art(test, labels, stats, regions, [1, 2], [])
        assert np.array_equal(test, labels if competing == 2 else original)
    _keep_intact_art(owners, labels, stats, regions, [1, 2], ["object"])
    assert owners[30, 35] == 2


@pytest.mark.parametrize(
    "first,second,mark,expected",
    [
        ("2°℃", "2°℃", True, True),
        ("42 cm", "42 cm", True, True),
        ("2°C", "2°F", True, False),
        ("3 m", "3 m", False, False),
        ("cold", "cold", True, False),
        ("123", "123", True, False),
    ],
)
def test_partial_meter_reading_stays_together_only_with_one_known_host(
    monkeypatch, first, second, mark, expected
):
    rgb = np.full((90, 130, 3), 255, dtype=np.uint8)
    stats = np.array(
        [[0, 0, 130, 90, 0], [8, 22, 20, 35, 300], [31, 23, 10, 12, 75], [44, 22, 18, 35, 133]]
    )
    key = (8, 22, 62, 57)
    row = dict(px=key, cids=[1, 2, 3], count=3)
    monkeypatch.setattr(triage, "_recognizer", lambda: object())

    def read(_, rows, retry=False):
        yield key, second if retry else first, 0.87 if retry else 0.75

    monkeypatch.setattr(triage, "_read", read)
    actual = triage.joined_caption_rows(
        rgb,
        [row],
        stats,
        [dict(id="name", text="reading")],
        disputed=[row],
        readouts={key: "name"} if mark else {},
    )
    assert actual == (dict.fromkeys(row["cids"], "name") if expected else {})


def test_complete_caption_recovers_two_disconnected_groups_of_handwriting(monkeypatch):
    rgb = np.full((100, 350, 3), 255, dtype=np.uint8)
    stats = np.array(
        [
            [0, 0, 350, 100, 0],
            [10, 10, 91, 35, 720],
            [112, 10, 86, 35, 820],
            [209, 15, 71, 44, 1307],
            [280, 24, 30, 21, 408],
        ],
        dtype=np.int32,
    )
    line = dict(px=(10, 10, 198, 45), count=2, cids=[1, 2])
    monkeypatch.setattr(triage, "_recognizer", lambda: object())

    def read(_, rows, retry=False):
        for bounds in rows:
            yield bounds, ("day and night" if bounds[2] == 310 else "day and nig"), 0.98

    monkeypatch.setattr(triage, "_read", read)
    assert triage.joined_caption_rows(
        rgb,
        [line, dict(px=(280, 24, 310, 45), count=1, cids=[4])],
        stats,
        [dict(id="phrase", text="day and night")],
    ) == dict.fromkeys([1, 2, 3, 4], "phrase")


@pytest.mark.parametrize("problem", ["partial", "no_seed", "second_caption", "open_fill", "plain"])
def test_only_a_single_measured_colored_inscription_collects_its_interior_ink(problem):
    from chalk.animation.exhausted_mapping import _keep_inscriptions
    from chalk.animation.pixel_cache import components

    rgb = np.full((50, 70, 3), 255, dtype=np.uint8)
    rgb[5:44, 5:66] = 8
    rgb[7:42, 7:64] = (254, 212, 40) if problem != "plain" else (205, 205, 205)
    rgb[10:14, 13:17] = 5
    rgb[17:27, 13:17] = 5
    rgb[30:37, 34:50] = 8
    rgb[13:18, 48:53] = 9
    if problem == "open_fill":
        rgb[5:18, 14:16] = 15
    active = rgb.min(axis=2) < 235
    _, groups, stats, _ = components(active)
    original = rgb.copy()
    owners = active.astype(np.uint16)
    # A truncated word selector captures only the base of the first letter.
    if problem != "no_seed":
        owners[21:26, 13:17] = 2
    owners[13:18, 48:53] = 3
    regions = [{"id": "note"}, {"id": "words"}, {"id": "other"}]
    box = dict(x=60, y=80, width=880, height=790)
    shape = dict(
        id="note",
        kind="illustration",
        beat_id="b2",
        bounds=box,
        description="A folded card containing two lines of handwriting.",
    )
    caption = dict(id="words", text="sample", beat_id="b2", bounds=dict(box, y=540, height=150))
    labels = [caption]
    if problem == "second_caption":
        labels.append(dict(caption, id="more"))
    before = owners.copy()
    _keep_inscriptions(owners, rgb, groups, stats, regions, dict(graphics=[shape], texts=labels))
    assert np.array_equal(original, rgb)
    if problem != "partial":
        assert np.array_equal(before, owners)
        return
    assert (owners[10:14, 13:17] == 2).all()
    assert (owners[17:27, 13:17] == 2).all()
    assert (owners[30:37, 34:50] == 2).all()
    assert (owners[13:18, 48:53] == 3).all()
    assert (owners[5:7, 5:66] == 1).all()
    assert owners[20, 25] == 1
    assert np.array_equal(owners > 0, active)
