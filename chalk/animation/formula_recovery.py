"""Recover a clipped standalone equation alongside independently verified captions."""

import cv2
import numpy as np

from . import component_recovery as groups
from .image_scene import darkest_channel
from .label_recovery import _STACKS, _fraction_box, _number_of_marks
from .local_inspect import CORE_INK_THRESHOLD, _detect_text_lines_cv
from .pixel_cache import components, rgb
from .text_triage import _literal, _read, _recognizer


def _verify_rows(pixels, captions, items):
    rows = {}
    for i, (x, y, end, base) in captions.items():
        patch = pixels[y:base, x:end]
        dx, dy, w, h = cv2.boundingRect(cv2.inRange(patch, (0,) * 3, (149,) * 3))
        if h < 10:
            return False
        rows[i] = [patch[dy : dy + h, dx : dx + w]]
    for retry in (False, True):
        for i, (seen, text, score) in zip(rows, _read(_recognizer(), rows, retry), strict=True):
            if (
                seen != i
                or score < (0.95 if retry else 0.90)
                or _literal(text) != _literal(items[i]["text"])
            ):
                return False
    return True


def _equation(pixels, ink, stats, assigned, box, expression):
    """Allow a clipped numerator or denominator, never extra or guessed digits."""
    x, y, right, base = box
    span = base - y
    sx, sy, w, h, area = stats.T
    nearby = (assigned == 0) & (sx + w / 2 >= x) & (sx + w / 2 < right)
    nearby &= (sy + h / 2 >= y - span) & (sy + h / 2 < base + span) & (h <= span)
    ids = []
    for cid in np.flatnonzero(nearby):
        if not cid:
            continue
        strip = np.s_[sy[cid] : sy[cid] + h[cid], sx[cid] : sx[cid] + w[cid]]
        colors = pixels[strip][ink[strip] == cid]
        # An adjacent coloured illustration can be inside the guessed box.
        # It still needs its own measured graphic owner.
        if np.median(np.ptp(colors, axis=1)) < 30:
            ids.append(cid)
    if len(ids) != _number_of_marks(expression):
        return None
    left, top = min(sx[ids]) - 3, min(sy[ids]) - 3
    end, bottom = max((sx + w)[ids]) + 3, max((sy + h)[ids]) + 3
    if min(left, top, pixels.shape[1] - end, pixels.shape[0] - bottom) < 0:
        return None
    if min(base, bottom) - max(y, top) <= 0:
        return None
    if not _fraction_box(pixels[top:bottom, left:end], expression, framed=False):
        return None
    return ids


def _detached_guides(stats, assigned, graphics, items, boxes):
    """Require agreement with a measured parent contour and its local guide."""
    for cid in np.flatnonzero(assigned[1:] == 0) + 1:
        x, y, w, h, _ = stats[cid]
        owners = set()
        for i in graphics:
            left, top, right, base = boxes[i]
            for other in np.flatnonzero(assigned == i):
                a, b, sw, sh, _ = stats[other]
                if sw < 0.35 * (right - left) or sh < 0.3 * (base - top):
                    continue
                # A dashed guide can sit beyond a clipped edge, but must
                # align with other measured dashes and the same illustration.
                if (
                    h >= 1.5 * w
                    and a <= x
                    and x + w <= a + sw
                    and top <= y < b
                    and "dashed" in items[i]["description"].lower()
                ):
                    peers = [
                        r
                        for r in stats[assigned == i]
                        if abs(r[1] - y) <= h / 2 and abs(r[2] - w) <= 2 and abs(r[3] - h) <= 3
                    ]
                    if len(peers) >= 2:
                        owners.add(i)
                # A horizontal bracket spans the complete source immediately
                # above a measured leader. The bracket belongs with the source.
                if (
                    w >= 12 * h
                    and 0 <= y - b - sh < h
                    and abs(x - a) <= h
                    and abs(x + w - a - sw) <= h
                    and any(
                        items[g].get("source_id") == items[i]["id"]
                        and boxes[g][0] <= x + w / 2 < boxes[g][2]
                        and boxes[g][1] <= y < boxes[g][3]
                        for g in graphics
                    )
                ):
                    owners.add(i)
        if len(owners) != 1:
            return False
        assigned[cid] = owners.pop()
    return True


def recover_formula_masks(image, regions, design, work):
    """The caller must still run the full renderer checks against these masks."""
    if any(t.get("embedded_in") for t in design["texts"]) or any(
        len(r.get("boxes", [])) != 1 or r.get("polygons") or r.get("mask") for r in regions
    ):
        return None
    by_id = {item["id"]: item for item in design["graphics"] + design["texts"]}
    items = {i: by_id[r["id"]] for i, r in enumerate(regions, 1)}
    formulas = [
        i
        for i, t in items.items()
        if "=" in t.get("text", "") and _STACKS.fullmatch(t["text"].replace(" ", ""))
    ]
    if len(formulas) != 1:
        return None
    formula = formulas[0]
    texts = [i for i, t in items.items() if "text" in t and i != formula]
    graphics = [i for i, t in items.items() if "text" not in t]
    pixels = rgb(image)
    h, w = pixels.shape[:2]
    boxes = {i: groups._box(r["boxes"][0], w, h) for i, r in enumerate(regions, 1)}
    if any(x >= a or y >= b for x, y, a, b in boxes.values()):
        return None
    n, ink, stats, _ = components((darkest_channel(pixels) < CORE_INK_THRESHOLD).view(np.uint8))
    if not 1 < n <= 1201:
        return None
    assigned = np.zeros(n, dtype=np.uint16)
    # Numerators can look like a short second line of the preceding caption.
    # Only match rows actually centered in a non-formula text selector.
    lines = [
        line
        for line in _detect_text_lines_cv(pixels, ink, stats, n)
        for x, y, end, base in [line["px"]]
        if any(
            boxes[i][0] <= (x + end) / 2 < boxes[i][2]
            and boxes[i][1] <= (y + base) / 2 < boxes[i][3]
            for i in texts
        )
    ]
    captions = groups._captions(pixels, ink, stats, boxes, texts, assigned, lines=lines)
    if not captions or not graphics:
        return None
    try:
        ids = _equation(
            pixels, ink, stats, assigned, boxes[formula], items[formula]["text"].replace(" ", "")
        )
        if not ids or not _verify_rows(pixels, captions, items):
            return None
    except Exception:
        return None
    assigned[ids] = formula
    if not groups._group_ink(pixels, ink, stats, boxes, graphics, assigned):
        if not _detached_guides(stats, assigned, graphics, items, boxes):
            return None
    if not set(items).issubset(assigned):
        return None
    return groups.materialize_masks(assigned[ink], regions, work, "formula")
