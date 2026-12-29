import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from chalk import lettering
from chalk.animation import source_content
from chalk.cues import frame, schedule
from chalk.regions import measure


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


@pytest.mark.parametrize(("gap", "drop", "groups"), [(28, 0, 1), (28, 6, 2), (35, 0, 2)])
def test_wide_word_space_requires_a_shared_baseline(gap, drop, groups):
    # Fixed pixel measurements keep this independent of the font rasterizer.
    board = _white()
    board[80:104, 100:108] = 0
    board[86 + drop : 104 + drop, 108 + gap : 116 + gap] = 0
    assert len(lettering._candidates(board)[1]) == groups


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


@pytest.mark.parametrize(
    ("title", "left", "right"),
    [
        ("पानी का चक्र", "बादल", "वर्षा"),
        ("पाण्याचे चक्र", "ढग", "पाऊस"),
        ("পানির চক্র", "মেঘ", "বৃষ্টি"),
        ("நீர் சுழற்சி", "மேகம்", "மழை"),
        ("నీటి చక్రం", "మేఘం", "వర్షం"),
        ("જળ ચક્ર", "વાદળ", "વરસાદ"),
        ("ಜಲಚಕ್ರ", "ಮೋಡ", "ಮಳೆ"),
        ("ജലചക്രം", "മേഘം", "മഴ"),
        ("ਜਲ ਚੱਕਰ", "ਬੱਦਲ", "ਮੀਂਹ"),
        ("ଜଳ ଚକ୍ର", "ମେଘ", "ବର୍ଷା"),
    ],
)
def test_bundled_detector_measures_native_letters_and_keeps_all_marks(title, left, right):
    try:
        header_font = ImageFont.truetype("Nirmala.ttc", 58)
        label_font = ImageFont.truetype("Nirmala.ttc", 42)
    except OSError:
        pytest.skip("Native glyph fixture requires the local Nirmala UI font.")

    layers = {}
    for text, position, font in [
        (title, (420, 65), header_font),
        (left, (200, 610), label_font),
        (right, (912, 530), label_font),
    ]:
        layer = Image.new("RGB", (1344, 756), "white")
        ImageDraw.Draw(layer).text(position, text, "black", font=font, anchor="lm")
        layers[text] = np.array(layer)
    rgb = np.minimum.reduce(list(layers.values()))
    cv2.circle(rgb, (665, 336), 122, (0, 0, 0), 6, cv2.LINE_AA)
    cv2.arrowedLine(rgb, (242, 400), (490, 302), (12, 55, 232), 8, cv2.LINE_AA)
    cv2.line(rgb, (810, 600), (1288, 600), (4, 4, 4), 5, cv2.LINE_AA)
    found = lettering.locate_text(rgb, title, [left, right])
    assert [text for text, _ in found] == [title, left, right]
    for text, mask in found:
        np.testing.assert_array_equal(mask, source_content(layers[text]))


@pytest.mark.parametrize("name", ["વાદળ", "ಮೋಡ", "മേഘം", "ਬੱਦਲ", "ମେଘ"])
def test_narrow_board_recovers_small_label_in_original_coordinates(monkeypatch, name):
    rgb = _white()
    rgb[350:380, 395:405] = 0
    rgb[350:380, 412:420] = 0
    rgb[382:387, 412:418] = 0

    def detect(board):
        if board.shape == rgb.shape:
            return []
        x, y = round(0.04 * len(rgb)), 350
        return [(x, y, 25, 30)]

    monkeypatch.setattr(lettering, "_line_boxes", detect)
    monkeypatch.setattr(lettering, "_recognize", None)
    [(found, mask)] = lettering.locate_text(rgb, None, [name])
    assert found == name
    np.testing.assert_array_equal(mask, source_content(rgb))


def test_joined_letters_and_detached_marks_share_one_instant_cue(monkeypatch):
    # Geometry fixture independent of the machine's installed fonts. Simulate
    # connected headline strokes, detached dots and two detected title words.
    rgb = _white()
    boxes = [(96, 25, 180, 50), (296, 25, 100, 50), (640, 225, 100, 50), (100, 354, 120, 50)]
    for x, y, w, _ in boxes:
        rgb[y + 12 : y + 16, x : x + w] = 0
        for start in range(x + 10, x + w, 20):
            rgb[y + 16 : y + 48, start : start + 4] = 0
        rgb[y : y + 5, x + 12 : x + 17] = 0
    # A nearby line and a colorful arrow must not become part of a label.
    rgb[278:281, 640:736] = 0
    cv2.arrowedLine(rgb, (290, 330), (490, 256), (12, 55, 232), 8)
    monkeypatch.setattr(lettering, "_line_boxes", lambda _: boxes)
    monkeypatch.setattr(lettering, "_recognize", None)
    track = dict(
        heading={"text": "जल चक्र"},
        duration_samples=72000,
        cues=[
            dict(
                beat_id="a",
                start_sample=0,
                end_sample=72000,
                labels=[dict(text="जल", start_sample=14700), dict(text="बादल", start_sample=34000)],
            )
        ],
    )
    board = measure(Image.fromarray(rgb), track)
    title, first, second, *art = board.parts
    assert [p["text"] for p in (title, first, second)] == ["जल चक्र", "जल", "बादल"]
    assert all(p["text_source"] == "layout" for p in (title, first, second))
    assert board.shift == 174
    assert board.owner[25, 108 + board.shift] == board.owner[50, 306 + board.shift] == 1
    assert board.owner[354, 112] == board.owner[400, 110] == 2
    assert board.owner[225, 652] == board.owner[270, 650] == 3
    assert board.owner[278, 680] > 3
    np.testing.assert_array_equal(board.pixels[100:], rgb[100:])
    np.testing.assert_array_equal(board.pixels[:100], np.roll(rgb[:100], board.shift, axis=1))
    _, events, _ = schedule(board, track, 0, {p["id"]: "a" for p in art}, {})
    instant = [(e["start_frame"], e["end_frame"]) for e in events if e["action"] == "show"]
    assert instant == [(frame(t), frame(t)) for t in (0, 14700, 34000)]


def test_ambiguous_label_count_does_not_invent_names_or_shift_timings(monkeypatch):
    rgb = _white()
    rgb[310:335, 88:98] = 0
    rgb[315:335, 103:112] = 0
    cv2.circle(rgb, (111, 260), 40, (40, 120, 244), -1)
    monkeypatch.setattr(lettering, "_line_boxes", lambda _: [(84, 305, 35, 33)])
    track = dict(
        heading={"text": None},
        cues=[dict(labels=[dict(text="நீர்", start_sample=50), dict(text="மழை", start_sample=90)])],
    )
    board = measure(Image.fromarray(rgb), track)
    part = board.parts[0]
    assert part["kind"] == "text" and part["text_source"] == "unassigned"
    assert part["text"] == "" and part["start_sample"] is None
    assert board.owner[320, 90] == board.owner[320, 106] == 1


def test_detector_mistaking_round_artwork_for_a_letter_leaves_it_drawable(monkeypatch):
    rgb = _white()
    cv2.circle(rgb, (420, 260), 100, (0, 0, 0), 6, cv2.LINE_AA)
    monkeypatch.setattr(lettering, "_line_boxes", lambda _: [(300, 140, 240, 240)])
    assert lettering.locate_text(rgb, "जल चक्र", ["सूर्य"]) == []


def test_particle_cluster_between_bengali_labels_does_not_steal_word_cues(monkeypatch):
    # Reproduce a board where OCR returned two individual molecules in
    # addition to the actual label lines. Neither is a free-standing letter.
    rgb = np.full((864, 1536, 3), 255, np.uint8)
    for x, y in [(360, 310), (912, 440)]:
        rgb[y : y + 5, x : x + 160] = 0
        for start in range(x + 8, x + 160, 16):
            rgb[y : y + 42, start : start + 6] = 0
    for x, y in [(697, 385), (706, 358), (727, 370), (747, 390), (770, 405), (722, 402)]:
        cv2.circle(rgb, (x, y), 8, (156, 156, 156), -1)
        cv2.circle(rgb, (x, y), 8, (0, 0, 0), 2, cv2.LINE_AA)
    boxes = [(880, 433, 244, 72), (739, 384, 18, 15), (691, 377, 17, 17), (342, 289, 231, 88)]
    monkeypatch.setattr(lettering, "_line_boxes", lambda _: boxes)
    names = ["নীল আলো", "চোখে পৌঁছায়"]
    found = lettering.locate_text(rgb, None, names)
    assert [name for name, _ in found] == names
    assert not any(mask[:, 600:840].any() for _, mask in found)


def test_long_label_out_of_order_keeps_its_word_cue():
    # The plant illustration put water at the roots, left of sunlight and air.
    # Both short labels retain their order when matching the much longer name.
    boxes = [(840, 79, 61), (961, 179, 74), (1045, 105, 63)]
    rows = [(x, np.ones((h, w), bool)) for x, w, h in boxes]
    names = ["సూర్యరశ్మి", "నీరు", "గాలి"]
    assert lettering._layout_names(rows, names) == ["నీరు", "సూర్యరశ్మి", "గాలి"]
    # Comparable widths or different lettering scales cannot establish identity.
    for size in [(74, 121), (126, 179)]:
        rows[1] = (961, np.ones(size, bool))
        assert lettering._layout_names(rows, names) == names


@pytest.mark.parametrize("mark_first", [True, False])
def test_duplicate_lower_telugu_mark_detection_keeps_one_complete_word(monkeypatch, mark_first):
    rgb = _white()
    rgb[285:320, 600:614] = 0
    rgb[296:320, 630:668] = 0
    rgb[323:336, 632:662] = 0
    # The lower mark extends below the main box but is included in the
    # word's normal component margin. OCR sometimes detects it twice.
    boxes = [(630, 321, 35, 18), (596, 280, 90, 48)]
    monkeypatch.setattr(lettering, "_line_boxes", lambda _: boxes if mark_first else boxes[::-1])
    [(name, mask)] = lettering.locate_text(rgb, None, ["పచ్చదనం"])
    assert name == "పచ్చదనం"
    np.testing.assert_array_equal(mask, source_content(rgb))


def test_repeated_heading_words_resolve_reversed_labels_only_when_unambiguous():
    drop = np.zeros((40, 50), bool)
    drop[:4] = drop[:, 6:11] = drop[:, 39:45] = True
    ray = drop.T.copy()
    heading = np.zeros((60, 160), bool)
    heading[8:48, 5:55] = drop
    heading[8:48, 70:90] = True
    heading[5:55, 104:144] = ray
    names = ["बूंद", "किरण"]
    rows = [(30, ray[::2, ::2]), (66, drop[::2, ::2])]
    assert lettering._layout_names(rows, names, "बूंद में किरण", heading) == names[::-1]
    rows[1] = (66, ray)
    assert lettering._layout_names(rows, names, "बूंद में किरण", heading) == names


def test_wrapped_label_near_dashed_rule_excludes_only_the_rule():
    text = np.minimum(_letters("more", (120, 210), 1.2, 3), _letters("time", (120, 244), 1.2, 3))
    board = text.copy()
    for y in range(60, 410, 22):
        cv2.line(board, (110, y), (110, y + 12), (0, 0, 0), 2)
    labels = dict(lettering.locate_text(board, None, ["more time"], guided=True))
    assert list(labels) == ["more time"]
    np.testing.assert_array_equal(labels["more time"], source_content(text))


def test_label_row_discards_tall_leader_but_keeps_ordinary_numeral():
    stats = np.asarray(
        [
            [0, 0, 840, 480, 0],
            [100, 200, 13, 30, 224],
            [117, 200, 15, 30, 222],
            [134, 200, 5, 30, 147],
            [147, 200, 20, 30, 211],
            [120, 60, 26, 138, 543],
            [92, 202, 4, 27, 88],
        ],
        dtype=np.int32,
    )
    assert lettering._label_row([1, 2, 3, 4, 5, 6], stats) == [1, 2, 3, 4, 6]
    assert lettering._label_row([1, 2, 3], stats) == [1, 2, 3]
