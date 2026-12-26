"""Identify painted marker lettering without typesetting or redrawing any pixels."""

from difflib import SequenceMatcher
from functools import cache
from threading import Lock

import cv2
import numpy as np
from rapidocr_onnxruntime.ch_ppocr_rec import TextRecognizer
from rapidocr_onnxruntime.main import DEFAULT_CFG_PATH
from rapidocr_onnxruntime.utils import read_yaml, update_model_path

from .animation import source_content

_model_lock = Lock()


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
            row = overlap >= short * 0.35 and gap <= tall * 0.85 and short >= tall * 0.34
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


def _ink(rgb: np.ndarray, components: np.ndarray, group: list[int]) -> np.ndarray:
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


def locate_text(
    rgb: np.ndarray, heading: str | None, labels: list[str]
) -> list[tuple[str, np.ndarray]]:
    """Return native boolean masks, heading first, then labels and confident extra text."""
    height, width = rgb.shape[:2]
    ids, groups, stats = _candidates(rgb)
    crops = []
    lines = []
    single = any(len(_normal(s)) == 1 for s in [heading or "", *labels])
    for group in groups:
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
