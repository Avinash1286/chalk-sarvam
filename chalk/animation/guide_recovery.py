"""Measure objects joined by a printed horizontal comparison guide."""

import cv2
import numpy as np

from .component_recovery import _box, materialize_masks
from .image_scene import darkest_channel
from .local_inspect import CORE_INK_THRESHOLD
from .pixel_cache import components, rgb


def _compare_row(pixels, labels, stats, boxes, guide, panels):
    """Cut only at a long, uniquely dark row joining several upright objects."""
    left, top, right, bottom = boxes[guide]
    margin = 3 * (bottom - top)
    start, end = max(0, top - margin), min(len(labels), bottom + margin)
    dark = pixels[start:end, left:right].max(axis=2) < 150
    rows = np.flatnonzero(dark.mean(axis=1) >= 0.88) + start
    if not 2 <= rows.size <= bottom - top or np.ptp(rows) != rows.size - 1:
        return None
    seam = rows[0]
    mid = rows[rows.size // 2]
    joint = labels[mid, (left + right) // 2]
    if not joint or np.mean(labels[mid, left:right] == joint) < 0.98:
        return None
    x, y, w, h, _ = stats[joint]
    if y >= seam or abs(x - left) + abs(x + w - right) > 0.05 * w or y + h - seam > 2 * margin:
        return None
    # Keep all guide ticks. Only entire, dense columns reaching the top
    # of the guide can leave it, each agreeing with one measured panel.
    shared = labels[y:seam, x : x + w] == joint
    _, parts, marks, _ = components(shared)
    assigned = np.full(len(marks), guide, dtype=np.uint16)
    assigned[0] = 0
    for j, (a, b, width, height, area) in enumerate(marks[1:], 1):
        if y + b + height != seam:
            return None
        if height == 1 or (height <= margin and width <= rows.size * 2):
            continue
        if height < 0.85 * (seam - y) or area < 0.7 * width * height:
            return None
        candidates = []
        for i in panels:
            lft, t, r, base = boxes[i]
            overlap = min(x + a + width, r) - max(x + a, lft)
            if overlap >= 0.8 * width and abs(t - y - b) <= margin and abs(seam - base) <= margin:
                candidates.append(i)
        if len(candidates) != 1:
            return None
        assigned[j] = candidates[0]
    if set(panels).difference(assigned):
        return None
    # Allow two antialias rows, then only short, isolated ticks.
    below = labels[rows[-1] + 3 : y + h, x : x + w]
    if below.size and np.any(np.mean(below == joint, axis=1) > 0.15):
        return None
    owners = np.zeros(labels.shape, dtype=np.uint16)
    owners[labels == joint] = guide
    owners[y:seam, x : x + w] = assigned[parts]
    return owners, joint


def _badge(pixels, labels, stats, boxes, owners, host, text):
    """Separate a detached dark glyph inside a bright outlined badge."""
    left, top, right, bottom = boxes[host]
    label = labels[(top + bottom) // 2, (left + right) // 2]
    if not label or np.any(owners[labels == label]):
        return None
    x, y, w, h, _ = stats[label]
    if abs(w - (right - left)) > 0.2 * w or abs(h - (bottom - top)) > 0.2 * h:
        return None
    view = np.s_[y : y + h, x : x + w]
    host_ink = labels[view] == label
    peak = pixels[view].max(axis=2)
    n, dark, shapes, _ = components(host_ink & (peak < 150))
    frames = [j for j in range(1, n) if shapes[j, 2] >= 0.9 * w and shapes[j, 3] >= 0.9 * h]
    if len(frames) != 1:
        return None
    glyph = (dark != frames[0]) & (dark != 0)
    if not glyph.any():
        return None
    a, b, width, height = cv2.boundingRect(glyph.view(np.uint8))
    lft, t, r, base = boxes[text]
    if not (lft <= x + a and x + a + width <= r and t <= y + b and y + b + height <= base):
        return None
    # A detached dot alone is insufficient when the body of the glyph
    # runs into the outline. Require both extent and clear space inside.
    if height < (base - t) / 2 or width < (r - lft) / 4:
        return None
    if np.any(dark[max(t - y, 0) : base - y, a : a + width] == frames[0]):
        return None
    edge = cv2.dilate(glyph.view(np.uint8), np.ones((5, 5), np.uint8)).view(bool)
    if np.any(edge & (~host_ink | (dark == frames[0]))):
        return None
    owners[view][host_ink] = host
    owners[view][edge & (peak < 225)] = text
    return label


def recover_guides(image, regions, design, work):
    """Propose a lossless partition for an aligned comparison and its captions.

    The caller separately requires exact OCR and production renderer inspection.
    """
    if any(r.get("polygons") or len(r.get("boxes", [])) != 1 for r in regions):
        return None
    index = {r["id"]: i for i, r in enumerate(regions, 1)}
    graphics = {index[g["id"]] for g in design["graphics"]}
    if any(t.get("embedded_in") and t["embedded_in"] not in index for t in design["texts"]):
        return None
    badges = {
        index[t["id"]]: index[t["embedded_in"]] for t in design["texts"] if t.get("embedded_in")
    }
    if len(set(badges.values())) != len(badges) or not set(badges.values()) <= graphics:
        return None
    candidates = []
    for i in graphics:
        box = regions[i - 1]["boxes"][0]
        if box["width"] >= 350 and box["width"] >= 20 * box["height"]:
            candidates.append(i)
    if len(candidates) != 1:
        return None
    guide = candidates[0]
    panels = graphics - {guide} - set(badges.values())
    if len(panels) < 2 or guide in badges.values():
        return None
    pixels = rgb(image)
    h, w = pixels.shape[:2]
    boxes = {i: _box(region["boxes"][0], w, h) for i, region in enumerate(regions, 1)}
    if any(x >= a or y >= b for x, y, a, b in boxes.values()):
        return None
    n, labels, stats, _ = components(darkest_channel(pixels) < CORE_INK_THRESHOLD)
    if not 1 < n <= 1201:
        return None
    split = _compare_row(pixels, labels, stats, boxes, guide, panels)
    if split is None:
        return None
    owners, joint = split
    claimed = {joint}
    for text, host in badges.items():
        mark = _badge(pixels, labels, stats, boxes, owners, host, text)
        if mark is None:
            return None
        claimed.add(mark)
    # Follow whole glyphs. A measured caption may clip an end character,
    # but neighboring caption baselines must never compete for the same ink.
    captions = set(boxes) - graphics - badges.keys()
    for j in range(1, n):
        if j in claimed:
            continue
        x, y, width, height, area = stats[j]
        view = np.s_[y : y + height, x : x + width]
        if (
            area == 1
            and pixels[y, x].min() >= 220
            and owners[max(0, y - 2) : y + 3, max(0, x - 2) : x + 3].any()
        ):
            continue
        matches = []
        for i in captions:
            left, top, right, bottom = boxes[i]
            line = bottom - top
            if (
                top - line / 6 <= y
                and y + height <= bottom + line / 6
                and left - line * 0.6 <= x
                and x + width <= right + line * 0.6
            ):
                matches.append(i)
        if len(matches) != 1:
            return None
        owners[view][labels[view] == j] = matches[0]
    if set(boxes).difference(np.unique(owners)):
        return None
    return materialize_masks(owners, regions, work, "guide")
