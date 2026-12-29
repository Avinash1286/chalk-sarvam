"""Reconnect measured illustration fragments without changing their pixels."""

import re

import numpy as np

from .component_recovery import _box, _group_ink, materialize_masks
from .contact_recovery import _captions_in_rows
from .image_scene import darkest_channel
from .local_inspect import CORE_INK_THRESHOLD, _detect_text_lines_cv
from .pixel_cache import components, rgb
from .text_triage import _literal, _read, _recognizer


def _reading_rows(pixels, labels, stats, boxes, texts, items):
    """A displaced line must be unique in both OCR and the original script."""
    lines = _detect_text_lines_cv(pixels, labels, stats, len(stats))
    if not lines or len(lines) > 32:
        return None
    rows = {i: [pixels[t:b, x:r]] for i, line in enumerate(lines) for x, t, r, b in [line["px"]]}
    claimed = np.zeros(len(stats), np.uint16)
    try:
        for j, seen, confidence in _read(_recognizer(), rows):
            if confidence < 0.90:
                continue
            matches = [i for i in texts if _literal(items[i]["text"]) == _literal(seen)]
            if not matches:
                continue
            if len(matches) != 1 or matches[0] in claimed:
                return None
            i = matches[0]
            x, y, r, b = lines[j]["px"]
            left, top, right, base = boxes[i]
            if not left < (x + r) / 2 < right or abs((top + base - y - b) / 2) > max(
                b - y, base - top
            ):
                return None
            ids = list(lines[j]["cids"])
            if claimed[ids].any():
                return None
            claimed[ids] = i
    except Exception:
        return None
    return None if set(texts).difference(claimed) else claimed


def _detached_marks(stats, assigned, boxes, graphics, items, *, authored=None):
    """Only reconnect authored marks with an unambiguous measured anchor."""
    pending = np.flatnonzero(assigned[1:] == 0) + 1
    if not len(pending) or set(graphics).difference(assigned):
        return False
    claims = {}
    x, y, w, h, area = stats.T
    cx, cy = x + w / 2, y + h / 2
    for i in graphics:
        item = items[i]
        prose = " ".join([item["description"], *item.get("internal_details", [])]).lower()
        left, top, right, base = boxes[i]
        span, height = right - left, base - top
        anchor = assigned == i
        hits = []
        if re.search(r"\b(question|exclamation) mark\b", prose):
            # A single compact dot under the stem, centered in its column.
            bottom = max((y + h)[anchor])
            ids = pending[
                (cx[pending] > left)
                & (cx[pending] < right)
                & (y[pending] >= bottom)
                & (y[pending] - bottom < height / 3)
                & (w[pending] < span * 0.7)
                & (h[pending] < height * 0.6)
                & (abs(w[pending] - h[pending]) <= h[pending] * 0.25)
                & (area[pending] > w[pending] * h[pending] * 0.5)
            ]
            if len(ids) == 1:
                hits.extend(ids)
        if "equals sign" in prose or "equality sign" in prose:
            ids = pending[
                (cx[pending] > left)
                & (cx[pending] < right)
                & (cy[pending] > top - height)
                & (cy[pending] < base + height)
                & (w[pending] > 2 * h[pending])
                & (area[pending] > 0.7 * w[pending] * h[pending])
            ]
            if len(ids) == 2:
                a, b = sorted(ids, key=y.__getitem__)
                if (
                    0 < y[b] - y[a] - h[a] < h[a]
                    and abs(cx[a] - cx[b]) < h[a] / 3
                    and abs(w[a] - w[b]) < w[a] / 10
                    and abs(h[a] - h[b]) < h[a] / 5
                ):
                    hits.extend(ids)
        if "dashed" in prose:
            # Walk from actual dashes, never fill their bounding rectangle.
            # A connected drawing must not be swallowed as part of a dotted line.
            scale = min(span, height)
            small = (np.maximum(w, h) < scale * 0.24) & (area < scale**2 * 0.015)
            seeds = np.flatnonzero(anchor & small)
            if len(seeds) >= 4:
                # A measured anchor can cover only half a dashed diagram.
                # Its authored bounds only extend the search window. Every
                # additional dash still has to connect back to a measured one.
                x0, y0, x1, y1 = authored[i] if authored else boxes[i]
                allowed = small.copy()
                if "bracket" in prose:
                    allowed |= (w > 4 * h) & (w < span / 2) & (h < scale / 5)
                available = set(pending[allowed[pending]])
                frontier = list(seeds)
                while frontier and available:
                    j = frontier.pop()
                    for k in tuple(available):
                        dx = max(0, x[k] - x[j] - w[j], x[j] - x[k] - w[k])
                        dy = max(0, y[k] - y[j] - h[j], y[j] - y[k] - h[k])
                        if dx**2 + dy**2 > (0.16 * scale) ** 2:
                            continue
                        if not (
                            min(x0, left - span / 2) < cx[k] < max(x1, right + span / 2)
                            and min(y0, top - height / 2) < cy[k] < max(y1, base + height / 2)
                        ):
                            continue
                        hits.append(k)
                        available.remove(k)
                        frontier.append(k)
        for j in hits:
            if j in claims and claims[j] != i:
                return False
            if any(
                x1 <= cx[j] <= x2 and y1 <= cy[j] <= y2
                for key, (x1, y1, x2, y2) in boxes.items()
                if key != i
            ):
                return False
            claims[j] = i
    if claims.keys() != set(pending):
        return False
    for j, i in claims.items():
        assigned[j] = i
    return True


def recover_marks(image, regions, design, work):
    if (
        any(t.get("embedded_in") for t in design["texts"])
        or any(g["kind"] != "illustration" for g in design["graphics"])
        or any(len(r.get("boxes", [])) != 1 or r.get("polygons") or r.get("mask") for r in regions)
    ):
        return None
    if not any(
        re.search(
            r"\b(?:dashed|question mark|exclamation mark|equals sign|equality sign)\b",
            g["description"],
            re.I,
        )
        for g in design["graphics"]
    ):
        return None
    pixels = rgb(image)
    h, w = pixels.shape[:2]
    boxes = {i: _box(r["boxes"][0], w, h) for i, r in enumerate(regions, 1)}
    if any(x >= r or y >= b for x, y, r, b in boxes.values()):
        return None
    n, labels, stats, _ = components(darkest_channel(pixels) < CORE_INK_THRESHOLD)
    if not 1 < n <= 1201:
        return None
    by_id = {i["id"]: i for i in design["graphics"] + design["texts"]}
    items = {i: by_id[r["id"]] for i, r in enumerate(regions, 1)}
    graphics = [i for i, item in items.items() if "text" not in item]
    texts = [i for i in items if i not in graphics]
    assigned = np.zeros(n, np.uint16)
    if not _captions_in_rows(pixels, labels, stats, boxes, texts, assigned):
        assigned = _reading_rows(pixels, labels, stats, boxes, texts, items)
        if assigned is None:
            return None
    if not _group_ink(pixels, labels, stats, boxes, graphics, assigned):
        authored = {i: _box(items[i]["bounds"], w, h) for i in graphics}
        if not _detached_marks(stats, assigned, boxes, graphics, items, authored=authored):
            return None
    if set(boxes).difference(assigned) or not assigned[1:].all():
        return None
    return materialize_masks(assigned[labels], regions, work, "mark")
