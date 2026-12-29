"""Recover intact arrows crossing the *boxes* of other isolated drawings."""

import re

import numpy as np
from scipy import ndimage

from ..lettering import uses_indic_layout
from .component_recovery import _box, _captions, _group_ink, materialize_masks
from .image_scene import darkest_channel
from .local_inspect import CORE_INK_THRESHOLD, _detect_text_lines_cv
from .pixel_cache import components, rgb


def _captions_in_rows(pixels, labels, stats, boxes, texts, assigned):
    # Adjacent lines can both overlap the search margins of one selector.
    # Use their center rows to anchor the original intact glyph detector.
    rows = {i: (x, (y + b) // 2, a, (y + b) // 2 + 1) for i, (x, y, a, b) in boxes.items()}
    # Two adjacent captions can share white space between ascenders and
    # descenders. Recover them only if the whole glyphs are inside one box.
    detached = []
    for i in texts:
        x, y, a, b = boxes[i]
        if any(
            i != j and min(a, r) > max(x, left) and min(b, d) > max(y, t)
            for j, (left, t, r, d) in boxes.items()
            if j in texts
        ):
            detached.append(i)
    captions = {}
    lines = _detect_text_lines_cv(pixels, labels, stats, len(stats))
    glyphs = {j for line in lines for j in line["cids"]}
    for i in detached:
        x, y, a, b = boxes[i]
        sx, sy, w, h, _ = stats.T
        ids = np.flatnonzero((sx >= x) & (sy >= y) & (sx + w <= a) & (sy + h <= b))
        if not ids.size or assigned[ids].any() or not glyphs.issuperset(ids):
            return False
        # OCR sees dark ink only. An adjacent colored mark must not disappear
        # from a diagram just because its box also encloses a line of text.
        for j in ids:
            patch = pixels[y:b, x:a][labels[y:b, x:a] == j]
            if not (patch.max(axis=1) < 150).any():
                return False
        assigned[ids] = i
        captions[i] = boxes[i]
    remaining = [i for i in texts if i not in captions]
    if remaining:
        staged = assigned.copy()
        found = _captions(pixels, labels, stats, rows, remaining, staged, lines=lines)
        if found:
            assigned[:] = staged
            captions.update(found)
        else:
            for i in remaining:
                staged = assigned.copy()
                found = _captions(pixels, labels, stats, rows, [i], staged, lines=lines)
                if found:
                    assigned[:] = staged
                    captions.update(found)
    # The detector needs at least two components. Look for a single detached
    # word on the same baseline, or a connected word just outside its selector.
    # The caller still requires OCR on every complete caption before accepting.
    for i in remaining:
        x, y, a, b = captions.get(i, boxes[i])
        height = b - y
        matches = []
        for j in np.flatnonzero(assigned[1:] == 0) + 1:
            left, top, w, h, _ = stats[j]
            if not (0.6 * height <= h <= 1.5 * height and w >= 1.5 * h):
                continue
            if i in captions:
                if not (
                    0 <= max(left - a, x - left - w) <= height / 2
                    and min(b, top + h) - max(y, top) >= 0.7 * height
                ):
                    continue
            elif not (
                x <= left
                and left + w <= a
                and w >= (a - x) / 3
                and max(top - b, y - top - h) <= height / 2
            ):
                continue
            view = np.s_[top : top + h, left : left + w]
            if np.mean(pixels[view][labels[view] == j].max(axis=1) < 100) > 0.70:
                matches.append(j)
        if len(matches) == 1:
            assigned[matches[0]] = i
        elif matches or i not in captions:
            return False
    return True


def _lane(stats, assigned, box):
    """Find one shaft, two ends around an object, or an aligned run of dashes."""
    x, y, a, b = box
    vertical = b - y > a - x
    if vertical:
        x, y, a, b = y, x, b, a
    span, thickness = a - x, b - y
    if span < 2 * thickness:
        return None
    strokes = []
    for j in np.flatnonzero(assigned[1:] == 0) + 1:
        left, top, width, height, area = stats[j]
        if vertical:
            left, top, width, height = top, left, height, width
        right = left + width
        center = top + height / 2
        if (
            area < 8
            or width < thickness / 2
            or width > span * 1.2
            or height > 2.25 * thickness
            or area > width * thickness
            or abs(center - (y + b) / 2) > thickness
            or min(b, top + height) <= max(y, top)
            or min(a, right) - max(x, left) < width / 2
        ):
            continue
        # A wide drawing touching this lane is never trimmed to fit. Only
        # allow compact end marks at the tip of an otherwise thin dashed run.
        if width < 2 * height and not (
            span >= 8 * thickness
            and width >= 0.75 * height
            and min(abs(left - x), abs(right - a)) <= 2 * thickness
        ):
            continue
        strokes.append((left, right, center, j))
    if not strokes:
        return None
    strokes.sort()
    if strokes[-1][1] - strokes[0][0] < 0.6 * span:
        return None
    if len(strokes) == 2 and (
        strokes[0][1] >= strokes[1][0] or abs(strokes[0][2] - strokes[1][2]) > thickness / 2
    ):
        return None
    if len(strokes) == 2 and any(end - start < span / 7 for start, end, _, _ in strokes):
        return None
    if len(strokes) > 2:
        if np.ptp([center for _, _, center, _ in strokes]) > thickness / 3:
            return None
        if any(
            not 0 < nxt[0] - prev[1] <= thickness
            for prev, nxt in zip(strokes, strokes[1:], strict=False)
        ):
            return None
    return [j for _, _, _, j in strokes]


def _joined_leader(owners, labels, boxes, source, target, leader):
    """Trace a same-beat leader projecting through empty space towards a second panel."""
    x, y, a, b = boxes[source]
    left, top, _, bottom = boxes[target]
    start, upper, end, lower = boxes[leader]
    if not (x < start < end < a <= left and left - a <= (a - x) / 10):
        return False
    # The source's far side must be one thin connected arm terminating next
    # to the target. Stop at the source object's first multi-run column.
    ys, xs = np.nonzero(owners[y:b, x:a] == source)
    if not xs.size:
        return False
    tip = x + int(xs.max())
    junction = labels[y + ys[xs.argmax()], tip]
    if not junction or not 0 < left - tip <= (a - x) / 10:
        return False
    arm = labels[:, x : tip + 1] == junction
    margin = 2 * (lower - upper)
    if not arm[max(0, upper - margin) : lower + margin, start - x : end - x].any():
        return False
    depth = arm.sum(axis=0)
    shaft = depth[start - x : end - x]
    if not shaft.size or not shaft.all():
        return False
    thickness = np.median(shaft)
    if not 1 <= thickness <= 10:
        return False
    runs = (arm[1:] & ~arm[:-1]).sum(axis=0)
    # A split arrowhead can occupy several runs at the far end. Demand
    # a continuous shaft up to it, and keep the whole small tip together.
    head = min(tip - start, round(5 * thickness))
    if head < 1 or depth[-head:].max() > 4 * thickness:
        return False
    body = np.flatnonzero(((runs > 1) | (depth > 4 * thickness))[:-head])
    if not body.size:
        return False
    seam = int(body[-1]) + 1
    if not x + (a - x) / 2 < x + seam < start:
        return False
    tail = arm[:, seam:]
    if not tail.any(axis=0).all() or not tail[top:bottom, -1].any():
        return False
    if not (owners[tail[:, -1], left : left + 8] == target).any():
        return False
    trace = np.flatnonzero(tail[:, 0])
    for col in range(seam - 1, -1, -1):
        # Continue along the same stroke even when a distant part of the
        # source object occupies that column. Stop where the contours join.
        rows = np.flatnonzero(arm[:, col])
        hits = rows[(rows >= trace[0] - 1) & (rows <= trace[-1] + 1)]
        if not hits.size:
            return False
        trace = next(
            part
            for part in np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1)
            if hits[0] in part
        )
        if hits[-1] > trace[-1] or len(trace) > 2 * thickness:
            break
        owners[trace, x + col] = leader
    else:
        return False
    owners[:, x + seam : tip + 1][tail] = leader
    return True


def _floating_outline(pixels, labels, stats, boxes, drawings, bodies, assigned):
    """Confirm one detached, empty colored outline above its illustrated host.

    Require agreement between the director, a closed air pocket and one close
    neighbor. A selector clipped at the top must never absorb unrelated ink.
    """
    missing = np.flatnonzero(assigned[1:] == 0) + 1
    if len(missing) != 1 or set(bodies).difference(assigned):
        return False
    idx = missing[0]
    x, y, w, h, area = stats[idx]
    if min(w, h) < 12 or not 0.5 < w / h < 3 or area > 0.4 * w * h:
        return False
    if any(
        min(right, x + w) > max(left, x) and min(bottom, y + h) > max(top, y)
        for left, top, right, bottom in boxes.values()
    ):
        return False
    mark = labels[y : y + h, x : x + w] == idx
    inside = ndimage.binary_fill_holes(mark) & ~mark
    if inside.sum() < 0.35 * w * h or labels[y : y + h, x : x + w][inside].any():
        return False
    samples = pixels[y : y + h, x : x + w][mark]
    if np.median(np.ptp(samples, axis=1)) < 80:
        return False
    # All neighboring ink must point to the same host, even if a second
    # illustration has a misaligned bounding box.
    pad = max(3, h // 6)
    nearby = labels[max(0, y - pad) : y + h + pad, max(0, x - pad) : x + w + pad]
    owners = set(assigned[np.unique(nearby)]) - {0}
    if len(owners) != 1 or (owner := owners.pop()) not in bodies:
        return False
    left, top, right, bottom = boxes[owner]
    if not (left <= x and x + w <= right and 0 <= top - (y + h) <= pad and h < bottom - top):
        return False
    details = drawings[owner].get("internal_details", ())
    if not any(
        re.search(r"\b(?:empty|hollow|outline)\b", text, re.I)
        and re.search(r"\b(?:above|overhead)\b", text, re.I)
        for text in details
    ):
        return False
    assigned[idx] = owner
    return True


def recover_insets(image, regions, design, work):
    """Recover detached dark lettering inside illustrated panels on white paper.

    A filled badge requires a different cut. Here each letter must be a complete
    connected component, wholly inside its named panel and surrounded by paper.
    The caller still reads every caption by OCR and verifies renderer ownership.
    """
    hosts = {t["id"]: t["embedded_in"] for t in design["texts"] if t.get("embedded_in")}
    if not hosts or any(g["kind"] != "illustration" for g in design["graphics"]):
        return None
    if any(len(r.get("boxes", [])) != 1 or r.get("polygons") or r.get("mask") for r in regions):
        return None
    inventory = {r["id"]: i for i, r in enumerate(regions, 1)}
    drawings = [inventory[g["id"]] for g in design["graphics"]]
    texts = [inventory[t["id"]] for t in design["texts"]]
    if not set(hosts.values()).issubset(g["id"] for g in design["graphics"]):
        return None
    pixels = rgb(image)
    h, w = pixels.shape[:2]
    boxes = {i: _box(r["boxes"][0], w, h) for i, r in enumerate(regions, 1)}
    if any(x >= a or y >= b for x, y, a, b in boxes.values()):
        return None
    n, labels, stats, _ = components(darkest_channel(pixels) < CORE_INK_THRESHOLD)
    if not 1 < n <= 1201:
        return None
    assigned = np.zeros(n, dtype=np.uint16)
    if not _captions_in_rows(pixels, labels, stats, boxes, texts, assigned):
        return None
    if not _group_ink(pixels, labels, stats, boxes, drawings, assigned):
        return None
    if set(boxes).difference(assigned) or not assigned[1:].all():
        return None
    for rid, host in hosts.items():
        x, y, a, b = boxes[inventory[host]]
        glyphs = np.flatnonzero(assigned == inventory[rid])
        left, top, width, height, _ = stats[glyphs].T
        if (
            (left <= x).any()
            or (top <= y).any()
            or (left + width >= a).any()
            or (top + height >= b).any()
        ):
            return None
        # A white gutter isolates the entire word, including any dots.
        patch = np.s_[
            top.min() - 1 : (top + height).max() + 1, left.min() - 1 : (left + width).max() + 1
        ]
        ink = labels[patch]
        if (
            set(np.unique(ink)) != {0, *glyphs}
            or pixels[patch][ink == 0].min() < CORE_INK_THRESHOLD
        ):
            return None
    return materialize_masks(assigned[labels], regions, work, "inset")


def recover_contacts(image, regions, design, work):
    """Recover isolated strokes or a proven same-beat leader, retaining all ink."""
    if any(
        r.get("pixel_mode") != "all" or r.get("polygons") or len(r.get("boxes", [])) != 1
        for r in regions
    ) or any(t.get("embedded_in") for t in design["texts"]):
        return None
    if uses_indic_layout(None, [t["text"] for t in design["texts"]]):
        return None
    lines = {g["id"] for g in design["graphics"] if g.get("kind") in ("arrow", "leader_line")}
    lanes = [i for i, r in enumerate(regions, 1) if r["id"] in lines]
    texts = [i for i, r in enumerate(regions, 1) if r["kind"] == "text"]
    bodies = [i for i, r in enumerate(regions, 1) if r["kind"] == "graphic" and i not in lanes]
    if not lanes or not bodies or not texts:
        return None
    pixels = rgb(image)
    height, width = pixels.shape[:2]
    boxes = {i: _box(r["boxes"][0], width, height) for i, r in enumerate(regions, 1)}
    if any(a <= x or b <= y for x, y, a, b in boxes.values()):
        return None
    n, labels, stats, _ = components(darkest_channel(pixels) < CORE_INK_THRESHOLD)
    if not 1 < n <= 1201:
        return None
    assigned = np.zeros(n, dtype=np.uint16)
    if not _captions_in_rows(pixels, labels, stats, boxes, texts, assigned):
        return None
    index = {r["id"]: i for i, r in enumerate(regions, 1)}
    drawings = {index[g["id"]]: g for g in design["graphics"]}
    joined = None
    for i in bodies.copy():
        g = drawings[i]
        x, y, right, bottom = boxes[i]
        if not g.get("arrow_route") or labels[y:bottom, x:right].any():
            continue
        source = index.get(g.get("source_id"))
        target = index.get(g.get("destination_id"))
        if (
            joined
            or source not in bodies
            or target not in bodies
            or len({i, source, target}) != 3
            or not g.get("beat_id")
            or g["beat_id"] != drawings[source].get("beat_id")
        ):
            return None
        joined = source, target, i
        bodies.remove(i)
    # Compute claims independently. Two lanes claiming even one dash are ambiguous.
    claims = {i: _lane(stats, assigned, boxes[i]) for i in lanes}
    for i, ids in claims.items():
        if not ids or assigned[ids].any():
            return None
        assigned[ids] = i
    # Keep a one-pixel neutral page seam with the first illustration. Never
    # discard border pixels, attach them to a title, or move them with text.
    for j in np.flatnonzero(assigned[1:] == 0) + 1:
        x, y, w, h, _ = stats[j]
        if (
            h == 1
            and w == width
            and y in (0, height - 1)
            and pixels[y].min() >= 150
            and np.ptp(pixels[y], axis=1).max() < 25
        ):
            assigned[j] = bodies[0]
    if not _group_ink(pixels, labels, stats, boxes, bodies, assigned) and not _floating_outline(
        pixels, labels, stats, boxes, drawings, bodies, assigned
    ):
        return None
    required = set(boxes) - ({joined[2]} if joined else set())
    if required.difference(assigned) or not assigned[1:].all():
        return None
    owners = assigned[labels]
    if joined and not _joined_leader(owners, labels, boxes, *joined):
        return None
    return materialize_masks(owners, regions, work, "contact")
