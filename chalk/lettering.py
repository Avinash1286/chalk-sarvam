"""Identify painted marker lettering without typesetting or redrawing any pixels."""

import re
from difflib import SequenceMatcher
from functools import cache
from threading import Lock

import cv2
import numpy as np
from rapidocr_onnxruntime.ch_ppocr_det import TextDetector
from rapidocr_onnxruntime.ch_ppocr_rec import TextRecognizer
from rapidocr_onnxruntime.main import DEFAULT_CFG_PATH
from rapidocr_onnxruntime.utils import read_yaml, update_model_path

from .animation import source_content

_model_lock = Lock()
# Devanagari through Malayalam cover every Indic script in the Studio catalog.
_INDIC = re.compile(r"[\u0900-\u0d7f]")


def uses_indic_layout(heading: str | None, labels: list[str]) -> bool:
    return any(_INDIC.search(text) for text in (heading or "", *labels))


@cache
def _detector():
    # The bundled recognizer's alphabet omits Indic scripts. Its companion
    # detector locates whole lines independently of the transcription alphabet.
    config = update_model_path(read_yaml(DEFAULT_CFG_PATH))["Det"]
    config.update(intra_op_num_threads=1, inter_op_num_threads=1, limit_side_len=480)
    return TextDetector(config)


def _line_boxes(rgb):
    with _model_lock:
        detect = _detector()
    # Only locate lines on the preview. Measure each stroke on the native image.
    scale = min(1.0, 960 / rgb.shape[1])
    preview = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    boxes, _ = detect(preview[..., ::-1])
    if boxes is not None:
        for box in boxes:
            yield cv2.boundingRect(box / scale)


@cache
def _reader():
    # Crops are upright and isolated. Skip loading the unused detection and
    # rotation models while retaining the pinned package's recognition settings.
    config = update_model_path(read_yaml(DEFAULT_CFG_PATH))["Rec"]
    config.update(intra_op_num_threads=1, inter_op_num_threads=1)
    return TextRecognizer(config)


def _recognize(crops: list[np.ndarray]) -> list[tuple[str, float]]:
    with _model_lock:
        read = _reader()
    return read(crops)[0]


def _candidates(rgb: np.ndarray) -> tuple[np.ndarray, list[list[int]], np.ndarray]:
    """Group neutral, compact components into rows. Keep dots above i/j with their stems."""
    height, width = rgb.shape[:2]
    core = cv2.inRange(rgb, (0, 0, 0), (130, 130, 130))
    _, ids, stats, _ = cv2.connectedComponentsWithStats(core)
    glyphs = []
    for i, (x, y, w, h, area) in enumerate(stats[1:].tolist(), 1):
        if area < 6 or w > min(2.5 * h, width * 0.16) or h > height * 0.19:
            continue
        if area < 0.19 * w * h:
            continue
        pixels = rgb[y : y + h, x : x + w][ids[y : y + h, x : x + w] == i]
        if pixels.mean() > 95 or np.ptp(pixels, axis=1).mean() > 30:
            continue
        glyphs.append((x, y, w, h, i))

    glyphs.sort()
    parents = {g[-1]: g[-1] for g in glyphs}

    def root(i: int) -> int:
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    dots = {}
    for k, (x, y, w, h, i) in enumerate(glyphs):
        for j in range(k + 1, len(glyphs)):
            u, v, _, b, other = glyphs[j]
            gap = u - (x + w)
            if gap > height * 0.19:
                break
            tall, short = max(h, b), min(h, b)
            overlap = min(y + h, v + b) - max(y, v)
            # A full word space can exceed one letter height when the glyphs
            # are narrow. Bridge it only between comparable letters sharing
            # a baseline. OCR can then split separately cued labels at the gap.
            aligned = short >= tall * 0.7 and abs(y + h - v - b) <= tall * 0.15
            spacing = tall * (1.2 if aligned else 0.85)
            row = overlap >= short * 0.35 and gap <= spacing and short >= tall * 0.34
            if row:
                parents[root(other)] = root(i)
            elif gap <= 0 and -overlap <= tall * 0.45 and short <= tall * 0.5:
                # Attach a dot to just one stem. Prefer the stem below (i/j)
                # but keep punctuation dots beneath a question or exclamation mark.
                mark, stem, above = (i, other, y < v) if h < b else (other, i, v < y)
                candidate = (not above, -overlap, stem)
                dots[mark] = min(candidate, dots.get(mark, candidate))

    for mark, (_, _, stem) in dots.items():
        parents[root(mark)] = root(stem)

    groups: dict[int, list[int]] = {}
    for i in parents:
        groups.setdefault(root(i), []).append(i)
    return ids, list(groups.values()), stats


def _ink(rgb: np.ndarray, components: np.ndarray, group: list[int] | np.ndarray) -> np.ndarray:
    """Reclaim native antialiasing, cutting ties with nearby leaders and outlines."""
    core = np.isin(components, group)
    minimum = np.minimum(np.minimum(rgb[..., 0], rgb[..., 1]), rgb[..., 2])
    maximum = np.maximum(np.maximum(rgb[..., 0], rgb[..., 1]), rgb[..., 2])
    neutral = maximum - minimum <= 40
    ink = source_content(rgb) & neutral
    _, regions = cv2.connectedComponents(ink.view(np.uint8))
    selected = np.unique(regions[core & ink])
    foreground = np.isin(regions, selected)
    distance = cv2.distanceTransform((~core).view(np.uint8), cv2.DIST_L1, 3)
    competing = (minimum < 155) & ~core & ((components > 0) | ~neutral)
    if competing.any():
        other = cv2.distanceTransform((~competing).view(np.uint8), cv2.DIST_L1, 3)
        foreground &= distance < other
    return foreground & (distance <= 10)


def _title_matches(rows, labels, heading, title):
    """Use repeated painted words as visual anchors when layout alone is ambiguous."""
    words = heading.split()
    if len(set(labels)) < 2 or not all(words.count(name) == 1 for name in labels):
        return None
    columns = np.flatnonzero(title.any(axis=0))
    gaps = np.diff(columns) - 1
    cuts = np.sort(np.argsort(gaps)[::-1][: len(words) - 1])
    if (
        len(cuts) != len(words) - 1
        or gaps[cuts].min() < cv2.boundingRect(title.view(np.uint8))[3] * 0.07
    ):
        return None

    def signature(mask):
        # Compare shapes at a common scale. Never resize or replace the
        # painted pixels used for the actual reveal.
        x, y, w, h = cv2.boundingRect(mask.view(np.uint8))
        ink = mask[y : y + h, x : x + w].astype(np.float32)
        return cv2.resize(ink, (96, 48), interpolation=cv2.INTER_AREA) > 0.5

    fragments = np.split(columns, cuts + 1)
    shapes = [signature(title[:, col[0] : col[-1] + 1]) for col in fragments]
    names = []
    for _, mask in rows:
        ink = signature(mask)
        scores = [(ink & shape).sum() / max(1, (ink | shape).sum()) for shape in shapes]
        best, second = sorted(scores, reverse=True)[:2]
        if best < 0.70 or best - second < 0.12:
            return None
        names.append(words[scores.index(best)])
    return names if sorted(names) == sorted(labels) else None


def _layout_names(rows, labels, heading=None, title=None):
    """Preserve narration order unless painted shapes disambiguate the labels."""
    if len(rows) != len(labels):
        # Missing or extra ink. Preserve the instantaneous reveal on the
        # nearest drawing cue instead of shifting the remaining names.
        return [""] * len(rows)
    if len(rows) < 2:
        return labels
    if heading and title is not None and title.any():
        matches = _title_matches(rows, labels, heading, title)
        if matches:
            return matches

    # An illustration may put a short label below the diagram instead of
    # between its neighbors. Only move a name if both its base-letter count
    # and its painted width clearly stand out at a comparable lettering size.
    lengths = [sum(c.isalnum() for c in label) for label in labels]
    longest, other = sorted(lengths, reverse=True)[:2]
    if not other or longest < 2 * other:
        return labels
    sizes = [cv2.boundingRect(mask.view(np.uint8))[2:] for _, mask in rows]
    widths, heights = zip(*sizes, strict=True)
    widest, runner_up = sorted(widths, reverse=True)[:2]
    if widest < 1.5 * runner_up or max(heights) > 1.4 * min(heights):
        return labels
    names = labels.copy()
    names.insert(widths.index(widest), names.pop(lengths.index(longest)))
    return names


def _indic_text(rgb, heading, labels):
    """Locate painted lines by layout. A planned name is a cue, not a transcription."""
    height, width = rgb.shape[:2]
    # A Devanagari or Bengali headline can connect an entire word. Do not
    # reject wide components or strip off detached vowel marks and dots.
    red, green, blue = cv2.split(rgb)
    lightest = cv2.max(cv2.max(red, green), blue)
    darkest = cv2.min(cv2.min(red, green), blue)
    core = cv2.inRange(lightest, 0, 145) & cv2.inRange(lightest - darkest, 0, 40)
    _, ids, stats, _ = cv2.connectedComponentsWithStats(core)
    left, top, widths, heights, pixels = stats.T
    # The detector can mistake a circular outline for the letter O. Keep
    # components at lettering scale and discard hollow diagram contours.
    # Small vowel marks may have just two dark pixels surrounded by antialiasing.
    glyph = (pixels >= 2) & (heights <= height * 0.19) & (pixels >= 0.1 * widths * heights)
    glyph[0] = False
    # A particle diagram can trigger a separate detection for each tiny ring.
    # Ignore repeated dots only when one is the entire detection. Marks above
    # or below a word must remain attached to its lettering.
    diameter = np.maximum(widths, heights)
    dots = glyph & (diameter <= 0.04 * height) & (np.minimum(widths, heights) >= 0.8 * diameter)
    claimed = np.zeros_like(core, dtype=bool)
    title = np.zeros_like(claimed)
    rows = []
    boxes = list(_line_boxes(rgb))
    if sum(y + h / 2 > height * 0.2 for _, y, _, h in boxes) < len(labels):
        # A narrow drawing with wide blank margins can leave small labels below
        # the detector's resolution. Inspect its ink span once at a closer scale.
        # Keep the full-board coordinates and only measure original pixels.
        x, _, span, _ = cv2.boundingRect(core)
        pad = round(height * 0.04)
        lo, hi = max(0, x - pad), min(width, x + span + pad)
        if span and hi - lo < width * 0.75:
            for u, v, w, h in _line_boxes(rgb[:, lo:hi]):
                if v + h / 2 > height * 0.2:
                    # Leave space for detached marks outside the smaller preview box.
                    extra = round(h * 0.08)
                    boxes.append((u + lo - extra, v - extra, w + 2 * extra, h + 2 * extra))
    # A detached lower mark may be detected both alone and inside the word.
    # Give the full line first claim on shared ink, regardless of detector order.
    for x, y, w, h in sorted(boxes, key=lambda box: box[2] * box[3], reverse=True):
        # Reject outlines that cross the box, and long, thin leaders.
        margin = round(0.18 * h)
        group = np.flatnonzero(
            glyph
            & (left >= x - margin)
            & (top >= y - margin)
            & (left + widths <= x + w + margin)
            & (top + heights <= y + h + margin)
            & ((widths < 8 * heights) | (heights >= h * 0.2))
        )
        if not group.size or heights[group].max() < h * 0.25:
            continue
        if group.size == 1 and dots[group[0]]:
            i = group[0]
            similar = dots & (np.abs(diameter - diameter[i]) <= 0.2 * diameter[i])
            distance = np.hypot(left[similar] - left[i], top[similar] - top[i])
            if np.count_nonzero(distance < 4 * diameter[i]) >= 3:
                continue
        pad = margin + 10
        area = np.s_[
            max(0, y - pad) : min(height, y + h + pad),
            max(0, x - pad) : min(width, x + w + pad),
        ]
        line = _ink(rgb[area], ids[area], group) & ~claimed[area]
        if not line.any():
            continue
        claimed[area] |= line
        if heading and y + h / 2 <= height * 0.2:
            # A detector may find individual words in the reserved title band.
            title[area] |= line
        else:
            mask = np.zeros_like(claimed)
            mask[area] = line
            rows.append((x + w / 2, mask))

    result = [(heading, title)] if title.any() else []
    # The board brief places sparse labels left to right in narration order.
    rows.sort(key=lambda row: row[0])
    names = _layout_names(rows, labels, heading, title)
    result.extend((name, mask) for name, (_, mask) in zip(names, rows, strict=True))
    return result


def _normal(text: str) -> str:
    return "".join(char for char in text.casefold() if char.isalnum()) or text.strip()


def _match(text: str, expected: list[str]) -> str | None:
    normalized = _normal(text)
    for name in expected:
        if normalized == _normal(name):
            return name
    if len(normalized) >= 4 and expected:
        score, name = max(
            (SequenceMatcher(None, normalized, _normal(name)).ratio(), name) for name in expected
        )
        if score >= 0.8:
            return name
    return None


def _separate_labels(
    text: str, mask: np.ndarray, names: dict[str, str]
) -> list[tuple[str, np.ndarray]] | None:
    """Split a shared row only when the transcription and a painted gap agree."""
    words = text.split()
    for i in range(1, len(words)):
        left = _normal(" ".join(words[:i]))
        right = _normal(" ".join(words[i:]))
        if left not in names or right not in names:
            continue
        cols = np.flatnonzero(mask.any(axis=0))
        if cols.size < 2:
            break
        gaps = np.diff(cols) - 1
        index = gaps.argmax()
        cut = (cols[index] + cols[index + 1]) // 2
        height = cv2.boundingRect(mask.view(np.uint8))[3]
        fraction = (cut - cols[0]) / (cols[-1] - cols[0])
        expected_fraction = len(left) / (len(left) + len(right))
        if gaps[index] < height * 0.2 or abs(fraction - expected_fraction) > 0.16:
            continue
        second = mask.copy()
        mask[:, cut:] = False
        second[:, :cut] = False
        return [(names[left], mask), (names[right], second)]
    return None


def _join_wrapped(
    rows: list[tuple[str, np.ndarray]], names: dict[str, str], heading: str | None
) -> list[tuple[str, np.ndarray]]:
    """Join nearby rows into a single cue only for an exact planned phrase."""
    joined = []
    used = set()
    for i, (text, mask) in enumerate(rows):
        if i in used:
            continue
        first = _normal(text)
        if text != heading and first not in names and any(key.startswith(first) for key in names):
            x, y, w, h = cv2.boundingRect(mask.view(np.uint8))
            for j in range(i + 1, len(rows)):
                if j in used:
                    continue
                tail, other = rows[j]
                second = _normal(tail)
                phrase = names.get(first + second)
                if not phrase or tail == heading or second in names:
                    continue
                u, v, a, b = cv2.boundingRect(other.view(np.uint8))
                overlap = min(x + w, u + a) - max(x, u)
                if overlap >= 0.5 * min(w, a) and -0.2 * h <= v - y - h <= 0.65 * max(h, b):
                    mask |= other
                    text = phrase
                    used.add(j)
                    break
        joined.append((text, mask))
    return joined


def _heading_fragments(detections, heading, height):
    """Match the complete title before a fuzzy suffix can claim its cue."""
    if not heading:
        return set()
    target = _normal(heading)
    band = []
    for index, ((text, _), (y, x, _, mask)) in enumerate(detections):
        if y >= height * 0.27 or not text.strip():
            continue
        _, _, w, h = cv2.boundingRect(mask.view(np.uint8))
        band.append((x, y, w, h, index, _normal(text)))
    band.sort()
    for start, (x, y, w, h, index, text) in enumerate(band):
        if not target.startswith(text):
            continue
        members = {index}
        edge = x + w
        for u, v, a, b, j, word in band[start + 1 :]:
            if u - edge > max(h, b):
                break
            if min(y + h, v + b) - max(y, v) < 0.6 * min(h, b):
                continue
            text += word
            members.add(j)
            if text == target:
                return members
            if not target.startswith(text):
                break
            edge = u + a
    return set()


def _label_row(group, stats):
    """Exclude a tall leader or repeating guide dash touching an OCR row.

    Never erase the pixels. Components left out of the row remain available
    to the graphic pass. Use several aligned letters as the reference.
    """
    if len(group) < 4:
        return group
    boxes = stats[group, :4]
    height = np.median(boxes[:, 3])
    top = np.median(boxes[:, 1])
    result = []
    for i in group:
        x, y, w, h = stats[i, :4]
        if h > 2.6 * height and y + h < top + height * 0.25:
            continue
        if h >= 3 * w and w < 0.18 * height:
            # A dashed rule beside a word can read as the digit one. Require
            # matching strokes above AND below before excluding this stroke.
            a, b, u, v = stats[1:, :4].T
            same = (abs(a - x) <= 2) & (abs(u - w) <= 2) & (abs(v - h) <= 0.45 * h)
            distance = b[same] - y
            if (abs(distance) < 5 * h).sum() >= 4 and distance.min() < 0 < distance.max():
                continue
        result.append(i)
    return result


def locate_text(
    rgb: np.ndarray, heading: str | None, labels: list[str], guided: bool = False
) -> list[tuple[str, np.ndarray]]:
    """Return native boolean masks, heading first, then labels and confident extra text."""
    if uses_indic_layout(heading, labels):
        return _indic_text(rgb, heading, labels)
    height, width = rgb.shape[:2]
    ids, groups, stats = _candidates(rgb)
    crops = []
    lines = []
    single = any(len(_normal(s)) == 1 for s in [heading or "", *labels])
    for group in groups:
        if guided:
            group = _label_row(group, stats)
            if not group:
                continue
        boxes = stats[group, :4]
        x, y = boxes[:, :2].min(axis=0).tolist()
        right, bottom = (boxes[:, :2] + boxes[:, 2:]).max(axis=0).tolist()
        if (len(group) < 2 and not single) or bottom - y < max(5, height * 0.009):
            continue
        # Pad for OCR independently of the painted edge used for heading placement.
        pad = max(3, round((bottom - y) * 0.12))
        area = np.s_[
            max(0, y - 10) : min(height, bottom + 10), max(0, x - 10) : min(width, right + 10)
        ]
        local = _ink(rgb[area], ids[area], group)
        if not local.any():
            continue
        crop = np.full_like(rgb[area], 255)
        crop[local] = rgb[area][local]
        x0, y0, w, h = cv2.boundingRect(local.view(np.uint8))
        crop = crop[y0 : y0 + h, x0 : x0 + w, ::-1]
        crops.append(
            cv2.copyMakeBorder(crop, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(255, 255, 255))
        )
        lines.append((y, x, area, local))
    if not crops:
        return []

    result = []
    names = {_normal(label): label for label in labels}
    claimed = np.zeros((height, width), bool)
    detected = sorted(zip(_recognize(crops), lines, strict=True), key=lambda pair: pair[1][:2])
    fragments = _heading_fragments(detected, heading, height)
    if fragments:
        for i in fragments:
            _, _, area, local = detected[i][1]
            claimed[area] |= local
        result.append((heading, claimed.copy()))
    for i, ((text, score), (y, _x, area, local)) in enumerate(detected):
        if i in fragments:
            continue
        text = text.strip()
        if not text:
            continue
        title = not fragments and heading and y < height * 0.27 and _match(text, [heading])
        exact = title or names.get(_normal(text))
        if not exact and (score < 0.85 or len(_normal(text)) < 2):
            exact = _match(text, labels)
            if not exact:
                continue
        mask = np.zeros_like(claimed)
        mask[area] = local & ~claimed[area]
        claimed[area] |= local
        if not mask.any():
            continue
        pair = None if exact else _separate_labels(text, mask, names)
        result.extend(pair or [(exact or text, mask)])
    if names:
        result = [
            (text if text == heading else _match(text, labels) or text, mask)
            for text, mask in _join_wrapped(result, names, heading)
        ]
    return sorted(result, key=lambda item: item[0] != heading)
