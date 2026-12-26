"""Identify painted marker lettering without typesetting or redrawing any pixels."""

from difflib import SequenceMatcher
from functools import cache
from threading import Lock

import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

from .animation import source_content

_model_lock = Lock()


@cache
def _reader():
    # Regions are already upright, grouped and isolated. Only run the recognizer.
    return RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1).text_rec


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

    for k, (x, y, w, h, i) in enumerate(glyphs):
        for j in range(k + 1, len(glyphs)):
            u, v, _, b, other = glyphs[j]
            gap = u - (x + w)
            if gap > height * 0.19:
                break
            tall, short = max(h, b), min(h, b)
            overlap = min(y + h, v + b) - max(y, v)
            row = overlap >= short * 0.35 and gap <= tall * 0.85 and short >= tall * 0.34
            dot = gap <= 0 and -overlap <= tall * 0.45 and short <= tall * 0.5
            if row or dot:
                parents[root(other)] = root(i)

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
    claimed = np.zeros((height, width), bool)
    for (text, score), (y, _x, area, local) in sorted(
        zip(_recognize(crops), lines, strict=True), key=lambda pair: pair[1][:2]
    ):
        text = text.strip()
        if not text:
            continue
        title = heading and y < height * 0.27 and _match(text, [heading])
        match = title or _match(text, labels)
        if not match and (score < 0.85 or len(_normal(text)) < 2):
            continue
        mask = np.zeros_like(claimed)
        mask[area] = local & ~claimed[area]
        claimed[area] |= local
        if mask.any():
            result.append((match or text, mask))
    return sorted(result, key=lambda item: item[0] != heading)
