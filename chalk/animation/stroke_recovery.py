"""Verify ownership of thin chromatic strokes crossing other board selectors."""

import re

import cv2
import numpy as np
from PIL import Image
from scipy import ndimage

from .component_recovery import _box, _captions
from .image_scene import darkest_channel
from .local_inspect import CORE_INK_THRESHOLD, _parse_hex_rgb
from .pixel_cache import components, rgb

_STROKES = re.compile(r"\b(?:lines?|rays?|beams?|arrows?|strokes?|connectors?)\b", re.I)


def _deviation(hue, target):
    delta = np.abs(hue - int(target))
    return np.minimum(delta, 180 - delta)


def _trace(hsv, boxes, owner, color):
    """Follow only thin connected runs of a color independently visible on blank paper."""
    hue, saturation, brightness = hsv
    left, top, right, bottom = boxes[owner]
    span = max(right - left, bottom - top)
    if span < 70:
        return None
    exposed = np.zeros(hue.shape, bool)
    exposed[top:bottom, left:right] = True
    for i, (x, y, end, base) in boxes.items():
        if i != owner:
            exposed[y:base, x:end] = False
    target = cv2.cvtColor(np.uint8([[color]]), cv2.COLOR_RGB2HSV)[0, 0, 0]
    saturated = (saturation >= 64) & (brightness > 120)
    candidates = exposed & saturated & (_deviation(hue, target) <= 7)
    if candidates.sum() < span:
        return None
    # A confident dominant paint tone is required. Never infer ownership from
    # a design swatch alone or follow dark strokes shared with letter outlines.
    peak = np.bincount(hue[candidates]).argmax()
    distance = _deviation(hue, peak)
    if (distance[candidates] <= 2).mean() < 0.80:
        return None
    seed = saturated & (distance <= 2)
    _, ids, stats, _ = components(seed)
    margin = round(span * 0.06)
    selected = []
    for idx, (x, y, w, h, area) in enumerate(stats[1:], 1):
        if (
            area >= 16
            and x >= left - margin
            and y >= top - margin
            and x + w <= right + margin
            and y + h <= bottom + margin
        ):
            selected.append(idx)
    if not selected or stats[selected, 2:4].max() < span * 0.35:
        return None
    mask = np.isin(ids, selected)
    depth = cv2.distanceTransform(mask.view(np.uint8), cv2.DIST_L2, 3)
    if depth.max() > 12 or np.mean(depth[mask] > 5) > 0.1:
        return None
    # Include only the painted edge close to a proven core. Keep black contours
    # intact where the path crosses an independently cued object.
    border = cv2.dilate(mask.view(np.uint8), np.ones((5, 5), np.uint8)).view(bool)
    return border & (distance <= 5) & (brightness > 120) & (saturation >= 18)


def _assign(labels, stats, assignment, graphics, boxes, captions, stroke):
    """Require a unique owner for every native component left by the separation."""
    clipped = []
    for j in np.flatnonzero(assignment[1:] == 0) + 1:
        x, y, w, h, area = map(int, stats[j])
        # A wide, joined final word may have missed the text line detector's
        # glyph filter. Extend one measured baseline only; OCR must confirm it.
        extensions = []
        for i, (a, b, c, d) in captions.items():
            lft, _, end, _ = boxes[i]
            if (
                lft <= x
                and x + w <= end
                and max(x - c, a - x - w) <= d - b
                and min(y + h, d) - max(y, b) >= (d - b) / 2
                and h <= 1.6 * (d - b)
            ):
                extensions.append(i)
        if len(extensions) == 1:
            assignment[j] = extensions[0]
            continue
        if extensions:
            return False
        owners = []
        for i in graphics:
            left, top, right, bottom = boxes[i]
            if not (left <= x + w / 2 <= right and top <= y + h / 2 <= bottom):
                continue
            view = labels[max(top, y) : min(bottom, y + h), max(left, x) : min(right, x + w)]
            if np.count_nonzero(view == j) > 0.8 * area:
                owners.append(i)
        if len(owners) == 2:
            # An isolated graphic within a surrounding outline must fill the
            # smaller selector, fit it closely and be detached from the host.
            for i, other in (owners, owners[::-1]):
                a, b, c, d = boxes[i]
                left, top, right, bottom = boxes[other]
                if (
                    left < a < c < right
                    and top < b < d < bottom
                    and w >= (c - a) * 0.7
                    and h >= (d - b) * 0.7
                ):
                    owners = [i]
                    break
        if len(owners) == 1:
            assignment[j] = owners[0]
        elif area <= 6:
            continue  # Only inherited if within three pixels of verified ink below.
        elif owners:
            return False
        else:
            clipped.append(j)
    # A crossing stroke can disconnect the tip of the object it crosses.
    # Demand a unique, much larger adjacent anchor on the very same seam.
    for j in clipped:
        x, y, w, h, area = map(int, stats[j])
        view = np.s_[max(0, y - 8) : y + h + 8, max(0, x - 8) : x + w + 8]
        patch = labels[view]
        seam = cv2.dilate((patch == j).view(np.uint8), np.ones((3, 3), np.uint8)).view(bool)
        if not stroke[view][seam].any():
            return False
        nearby = np.unique(patch)
        parents = {int(assignment[k]) for k in nearby if assignment[k] and stats[k, 4] >= area * 40}
        if len(parents) != 1 or not parents.issubset(graphics):
            return False
        assignment[j] = parents.pop()
    return True


def recover_strokes(image, regions, design, work):
    """Recover touching strokes without moving, regenerating or painting any ink."""
    if any(
        r.get("pixel_mode") != "all" or r.get("polygons") or len(r.get("boxes", [])) != 1
        for r in regions
    ) or any(t.get("embedded_in") for t in design["texts"]):
        return None
    drawings = {g["id"]: g for g in design["graphics"]}
    graphics = {i: drawings[r["id"]] for i, r in enumerate(regions, 1) if r["kind"] == "graphic"}
    colors = {}
    for i, g in graphics.items():
        if g.get("kind") in ("arrow", "leader_line") or _STROKES.search(g["description"]):
            color = _parse_hex_rgb(g.get("fill_color", ""))
            if color and np.ptp(color) >= 60:
                colors[i] = color
    if not colors:
        return None
    pixels = rgb(image)
    h, w = pixels.shape[:2]
    boxes = {i: _box(r["boxes"][0], w, h) for i, r in enumerate(regions, 1)}
    texts = [i for i in boxes if i not in graphics]
    core = darkest_channel(pixels) < CORE_INK_THRESHOLD
    hue, saturation, value = cv2.split(cv2.cvtColor(pixels, cv2.COLOR_RGB2HSV))
    hsv = hue.astype(np.int16), saturation, value
    stroke = np.zeros((h, w), dtype=np.uint16)
    for i, color in colors.items():
        if (mask := _trace(hsv, boxes, i, color)) is None:
            continue
        if stroke[mask].any():
            return None
        stroke[mask] = i
    if not stroke.any():
        return None
    remaining = set(graphics) - set(np.unique(stroke))
    n, labels, stats, _ = components(core & (stroke == 0))
    if not 1 < n <= 1201:
        return None
    assigned = np.zeros(n, dtype=np.uint16)
    captions = _captions(pixels, labels, stats, boxes, texts, assigned)
    if captions is None or not _assign(labels, stats, assigned, remaining, boxes, captions, stroke):
        return None
    owners = assigned[labels]
    owners[stroke > 0] = stroke[stroke > 0]
    if set(boxes).difference(np.unique(owners)):
        return None
    # Match the renderer's native paint assignment and inherited paper fringe.
    distances, nearest = ndimage.distance_transform_edt(owners == 0, return_indices=True)
    if np.any(core & (distances > 3)):
        return None
    owners = owners[nearest[0], nearest[1]]
    result = []
    for i, r in enumerate(regions, 1):
        path = work / f"stroke-{i}.png"
        Image.fromarray((owners == i).astype(np.uint8) * 255).save(path, compress_level=1)
        result.append(
            dict(
                id=r["id"],
                kind=r["kind"],
                description=r["description"],
                pixel_mode="all",
                mask=str(path.resolve()),
            )
        )
    return result
