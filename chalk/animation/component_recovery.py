"""Conservative whole-component recovery for measured, standalone selectors.

Only native ink labels are assigned. The caller still verifies lettering,
renderer ownership, source identity and heading placement on the result.
"""

from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from scipy import ndimage

from .image_scene import darkest_channel
from .local_inspect import CORE_INK_THRESHOLD, _detect_text_lines_cv, _parse_hex_rgb
from .pixel_cache import components, rgb


def _box(b, width, height):
    return (
        round(b["x"] * width / 1000),
        round(b["y"] * height / 1000),
        round((b["x"] + b["width"]) * width / 1000),
        round((b["y"] + b["height"]) * height / 1000),
    )


def _captions(pixels, labels, stats, boxes, texts, assignment, *, lines=None):
    """Match each standalone selector to a unique band of intact glyphs."""
    if lines is None:
        lines = _detect_text_lines_cv(pixels, labels, stats, len(stats))
    detected = {}
    for i in texts:
        left, top, right, bottom = boxes[i]
        rows = []
        for line in lines:
            x, y, end, base = line["px"]
            gap = max(top - base, y - bottom)
            overlap = min(end, right) - max(x, left)
            # A selector can end before the last word. In that case require
            # mutual center containment and a nearly complete fit of the box
            # inside the line. Competing lines and shared glyphs fail below.
            clipped = (
                left <= (x + end) / 2 < right
                and x <= (left + right) / 2 < end
                and overlap > (end - x) / 2
                and overlap >= 0.9 * (right - left)
            )
            if (
                line["count"] >= 2
                and (overlap >= 0.9 * (end - x) or clipped)
                and gap <= (base - y) / 2
            ):
                rows.append((x, y, end, base))
        if not rows or len(rows) > 3:
            return None
        rows.sort(key=lambda row: row[1])
        for first, second in zip(rows, rows[1:], strict=False):
            gap = second[1] - first[3]
            if not 0 < gap < min(first[3] - first[1], second[3] - second[1]) or min(
                first[2], second[2]
            ) <= max(first[0], second[0]):
                return None
        for x, y, end, base in rows:
            segment = labels[y:base, x:end]
            ids, counts = np.unique(segment[segment != 0], return_counts=True)
            # A merged outline or a second selector touching these glyphs
            # must go through the existing boundary and glyph checks.
            if not ids.size or assignment[ids].any() or not np.array_equal(counts, stats[ids, 4]):
                return None
            assignment[ids] = i
        detected[i] = (
            min(row[0] for row in rows),
            rows[0][1],
            max(row[2] for row in rows),
            rows[-1][3],
        )
    return detected


def _caption_grid(labels, boxes, items, captions, assignment):
    """Recover displaced columns from independent caption and artwork gutters.

    Use only complete rows in which every illustration has one unique caption
    on the same beat. Both the measured selector order and the lettering must
    support the same arrangement. OCR is mandatory before publication.
    """
    graphics = {i: item for i, item in items.items() if i not in captions}
    by_beat = {item.get("beat_id"): i for i, item in graphics.items()}
    if (
        len(by_beat) != len(graphics)
        or not all(by_beat)
        or any(g.get("kind") != "illustration" or g.get("arrow_route") for g in graphics.values())
    ):
        return False
    body = [i for i in captions if items[i].get("relative_size") != "title"]
    if (
        len(body) != len(graphics)
        or len(captions) != len(body) + 1
        or {items[i].get("beat_id") for i in body} != set(by_beat)
    ):
        return False
    top = next(captions[i][3] for i in captions if i not in body)
    rows = []
    for i in sorted(body, key=lambda idx: captions[idx][1]):
        if not rows or captions[i][1] >= min(captions[j][3] for j in rows[-1]):
            rows.append([])
        rows[-1].append(i)
    for row in rows:
        if len(row) < 2:
            return False
        row.sort(key=lambda idx: captions[idx][0])
        ids = [by_beat[items[i]["beat_id"]] for i in row]
        if any(boxes[a][2] > boxes[b][0] for a, b in zip(ids, ids[1:], strict=False)):
            return False
        bottom = min(captions[i][1] for i in row)
        band = labels[top:bottom]
        if len(band) < 8 or band[:3].any() or band[-3:].any():
            return False
        columns = np.flatnonzero(band.any(axis=0))
        gap = min(captions[i][3] - captions[i][1] for i in row) / 2
        groups = np.split(columns, np.flatnonzero(np.diff(columns) > gap) + 1)
        if len(groups) != len(row):
            return False
        for i, owner, group in zip(row, ids, groups, strict=False):
            x, right = group[0], group[-1] + 1
            panel = band[:, x:right]
            left, y, end, _ = captions[i]
            if (
                not left <= (x + right) / 2 <= end
                or np.count_nonzero(panel) < labels.size * 0.0005
                or y - top - np.flatnonzero(panel.any(axis=1))[-1] > labels.shape[0] / 5
            ):
                return False
            ink = np.unique(panel[panel != 0])
            if assignment[ink].any():
                return False
            assignment[ink] = owner
        top = max(captions[i][3] for i in row)
    return assignment[1:].all()


def _group_ink(pixels, labels, stats, boxes, graphics, assignment):
    """Locate entire contours by one majority anchor, including detached interiors."""
    votes = np.zeros((len(stats), len(graphics)), dtype=np.int32)
    for j, i in enumerate(graphics):
        left, top, right, bottom = boxes[i]
        votes[:, j] = np.bincount(labels[top:bottom, left:right].ravel(), minlength=len(stats))
    claims = 2 * votes > stats[:, 4, None]
    available = assignment == 0
    available[0] = False
    if np.any(available & (claims.sum(axis=1) > 1)):
        return False
    chosen = available & claims.any(axis=1)
    assignment[chosen] = np.asarray(graphics)[claims[chosen].argmax(axis=1)]
    if assignment[1:].all():
        return True
    # A textured page or a detached inset inside a closed outline may be
    # clipped by the box, but must not cross another graphic's boundary.
    core = (labels > 0).view(np.uint8)
    contours, _ = cv2.findContours(core, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    outlines = {}
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if w < 3 or h < 3:
            continue
        col, row = contour[0, 0]
        label = labels[row, col]
        outlines[label] = contour
        owner = assignment[label]
        if owner not in graphics:
            continue
        filled = np.zeros((h, w), np.uint8)
        cv2.drawContours(filled, [contour], -1, 1, cv2.FILLED, offset=(-x, -y))
        group = labels[y : y + h, x : x + w][filled.view(bool)]
        ids, counts = np.unique(group[group > 0], return_counts=True)
        if np.any((assignment[ids] != 0) & (assignment[ids] != owner)) or not np.array_equal(
            counts, stats[ids, 4]
        ):
            continue
        assignment[ids] = owner
    # Same corner-only allowance as anchored_component_masks. The paper pass
    # inherits one or two near-white corner pixels from the nearest anchor.
    height, width = labels.shape
    unresolved = []
    for idx in np.flatnonzero(assignment[1:] == 0) + 1:
        x, y, w, h, area = stats[idx]
        if (
            area > 2
            or (x and x + w != width)
            or (y and y + h != height)
            or pixels[y : y + h, x : x + w].min() < 220
        ):
            unresolved.append(idx)
    if not unresolved:
        return True
    # A tapered shape can have most of its pixels near its base. Allow a
    # clipped tip only for a single unclaimed outline and a single missing
    # selector. Both centers must agree and no other ink can compete.
    missing = set(graphics).difference(assignment)
    if len(unresolved) != 1 or len(missing) != 1:
        return False
    idx, owner = unresolved[0], missing.pop()
    column = graphics.index(owner)
    if idx not in outlines or np.count_nonzero(votes[idx]) != 1 or not votes[idx, column]:
        return False
    if np.count_nonzero(votes[1:, column]) != 1:
        return False
    x, y, w, h, _ = stats[idx]
    left, top, right, bottom = boxes[owner]
    center = ((left + right) / 2, (top + bottom) / 2)
    if (
        not left <= x + w / 2 < right
        or not top <= y + h / 2 < bottom
        or cv2.pointPolygonTest(outlines[idx], center, False) <= 0
        or min(right, x + w) - max(left, x) <= w / 2
        or min(bottom, y + h) - max(top, y) <= h / 2
    ):
        return False
    assignment[idx] = owner
    return True


def _parallel_strokes(pixels, box, parent):
    """Separate a row of detached, similarly sized marker strokes on a colored host."""
    left, top, right, bottom = box
    _, labels, stats, centers = components((pixels.max(axis=2) < 160).view(np.uint8))
    selected = []
    ids, counts = np.unique(labels[top:bottom, left:right], return_counts=True)
    for i, inside in zip(ids, counts, strict=False):
        if not i:
            continue
        x, y, w, h, area = stats[i]
        cx, cy = centers[i]
        # A loose selector can graze the host's much wider outline.
        # Leave that complete surrounding component with its original owner.
        if x < left and x + w > right and y < top and inside <= area * 0.05:
            continue
        if not (
            left <= cx < right and top <= cy < bottom and h >= 2 * w and h >= (bottom - top) / 2
        ):
            return None
        if inside <= area / 2:
            return None
        selected.append(i)
    if len(selected) < 3:
        return None
    heights = stats[selected, 3]
    spacing = np.diff(np.sort(centers[selected, 0]))
    if (
        heights.min() < 0.8 * heights.max()
        or np.ptp(centers[selected, 1]) > heights.min() / 4
        or spacing.min() < 0.65 * spacing.max()
    ):
        return None
    mask = np.isin(labels, selected)
    surround = cv2.dilate(mask.view(np.uint8), np.ones((5, 5), np.uint8)).view(bool)
    if not parent[surround].all() or np.median(np.ptp(pixels[surround & ~mask], axis=1)) < 36:
        return None
    return mask


def _material(samples):
    """Require a stable, saturated material across most of a painted object."""
    if len(samples) < 64:
        return None
    color = np.median(samples, axis=0)
    if np.ptp(color) < 72 or np.mean(np.max(np.abs(samples - color), axis=1) <= 32) < 0.55:
        return None
    return color


def _inset(pixels, light, labels, stats, box, color):
    """Follow an enclosed fill to its measured marker rim, never through host material."""
    left, top, right, bottom = box
    cx, cy = (left + right) // 2, (top + bottom) // 2
    idx = labels[cy, cx]
    x, y, w, h, area = stats[idx]
    if (
        not idx
        or x <= left
        or x + w >= right
        or y <= top
        or y + h >= bottom
        or area < (right - left) * (bottom - top) * 0.25
    ):
        return None
    # Restrict connected-component work to the observed object and a small
    # surrounding margin. Never resample, copy or move artwork from a peer.
    view = np.s_[top:bottom, left:right]
    ids = labels[view]
    seed = ids == idx
    paint = _material(pixels[view][seed])
    if paint is None or np.max(np.abs(paint - color)) > 24:
        return None
    # Small separate color compartments immediately above the main fill
    # may be divided by dark linework. Require the same hue and alignment.
    for other in np.unique(ids):
        if not other or other == idx:
            continue
        x0, y0, w0, h0, size = stats[other]
        if (
            y0 + h0 > y
            or y0 <= top
            or y - y0 - h0 > h
            or x0 < x
            or x0 + w0 > x + w
            or abs(x0 + w0 / 2 - x - w / 2) > w / 4
            or size < 64
        ):
            continue
        tone = _material(pixels[view][ids == other])
        if (
            tone is not None
            and np.argmax(tone) == np.argmax(color)
            and np.max(np.abs(tone - color)) <= 72
        ):
            seed |= ids == other
    # Measure marker thickness in native pixels. Require an intact first
    # ring and a clear drop in dark coverage before reaching the host.
    shape = np.zeros(seed.shape, np.uint8)
    contours, _ = cv2.findContours(seed.view(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(shape, contours, -1, 1, cv2.FILLED)
    rings = np.ceil(cv2.distanceTransform(1 - shape, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)).astype(
        np.int32
    )
    counts = np.bincount(rings.ravel())
    dark = ~light[view]
    rim = np.bincount(rings[dark], minlength=len(counts))
    ratios = rim[1:] / np.maximum(1, counts[1:])
    ends = np.flatnonzero(ratios < 0.65)
    if not ends.size or not 2 <= ends[0] <= min(h, w) / 5 or ratios[0] < 0.95:
        return None
    mask = shape.view(bool) | ((rings <= ends[0] + 1) & dark)
    # A solid black extension can stand clear against white paper. Attach it
    # only when detached from all surrounding ink except this object's top.
    above = np.s_[: y - top, x - left : x + w - left]
    patch = pixels[view][above]
    core = darkest_channel(patch) < CORE_INK_THRESHOLD
    _, pieces, geometry, _ = components(core)
    for part, (px, py, pw, ph, area) in enumerate(geometry[1:], 1):
        if (
            not px
            or not py
            or px + pw >= w
            or py + ph != len(core)
            or abs(px + pw / 2 - w / 2) > w / 4
            or area < 64
        ):
            continue
        piece = pieces == part
        if np.percentile(np.ptp(patch[piece], axis=1), 98) < 20 and np.any(mask[above] & piece):
            mask[above] |= piece
    if cv2.connectedComponents(mask.view(np.uint8))[0] != 2:
        return None
    return mask


def _repeated_insets(pixels, owners, parent, parts, graphics):
    """Resolve multiple contained objects only with unique independent color evidence."""
    host = owners == parent
    outside = host.copy()
    for left, top, right, bottom in parts:
        outside[top:bottom, left:right] = False
    host_tone = np.median(pixels[outside], axis=0) if outside.any() else None
    if host_tone is None:
        return None
    peers = []
    for i in graphics:
        if i != parent:
            tone = _material(pixels[owners == i])
            if tone is not None and np.max(np.abs(host_tone - tone)) > 48:
                peers.append(tone)
    if len(peers) < len(parts):
        return None
    light = pixels.max(axis=2) > 110
    _, labels, stats, _ = components(light)
    result = np.zeros_like(host)
    for left, top, right, bottom in parts:
        matches = []
        for j, color in enumerate(peers):
            mask = _inset(pixels, light, labels, stats, (left, top, right, bottom), color)
            if mask is not None:
                matches.append((j, mask))
        if len(matches) != 1:
            return None
        j, mask = matches[0]
        peers.pop(j)
        window = np.s_[top:bottom, left:right]
        occupied = mask & (owners[window] != 0)
        if not host[window][occupied].all() or result[window][occupied].any():
            return None
        result[window] |= occupied
    return result


def recover_components(
    image: Path, regions: list[dict], design: dict, work: Path
) -> list[dict] | None:
    """Propose disjoint native masks or decline ambiguous geometry without changing the board."""
    if any(
        r.get("mask")
        or r.get("polygons")
        or not r.get("boxes")
        or (r["kind"] == "text" and len(r["boxes"]) != 1)
        or r.get("pixel_mode") != "all"
        for r in regions
    ) or any(t.get("embedded_in") for t in design["texts"]):
        return None
    pixels = rgb(image)
    h, w = pixels.shape[:2]
    core = darkest_channel(pixels) < CORE_INK_THRESHOLD
    n, labels, stats, _ = components(core.view(np.uint8))
    if not 1 < n <= 1201:
        return None
    inventory = {t["id"]: t for t in design["texts"] + design["graphics"]}
    items = {i: inventory[r["id"]] for i, r in enumerate(regions, 1)}
    parts = {i: [_box(b, w, h) for b in r["boxes"]] for i, r in enumerate(regions, 1)}
    if any(
        left >= right or top >= bottom
        for group in parts.values()
        for left, top, right, bottom in group
    ):
        return None
    boxes = {i: group[0] for i, group in parts.items()}
    texts = [i for i, r in enumerate(regions, 1) if r["kind"] == "text"]
    graphics = [i for i in items if i not in texts]
    if not texts or not graphics:
        return None
    assigned = np.zeros(n, dtype=np.uint16)
    captions = _captions(pixels, labels, stats, boxes, texts, assigned)
    if not captions:
        return None
    nested = {}
    for i in graphics:
        parents = [
            j
            for j in graphics
            if len(parts[j]) == 1
            and all(
                boxes[j][0] < x and boxes[j][1] < y and end < boxes[j][2] and base < boxes[j][3]
                for x, y, end, base in parts[i]
            )
        ]
        if len(parents) > 1:
            return None
        if parents:
            nested[i] = parents[0]
        elif len(parts[i]) > 1:
            return None
    outer = [i for i in graphics if i not in nested]
    grouped = assigned.copy()
    if not _group_ink(pixels, labels, stats, boxes, outer, grouped) or not set(outer).issubset(
        grouped
    ):
        if nested or not _caption_grid(labels, boxes, items, captions, assigned):
            return None
        grouped = assigned
    owners = grouped[labels]
    for child, parent in nested.items():
        if len(parts[child]) > 1:
            insets = _repeated_insets(pixels, owners, parent, parts[child], outer)
            if insets is None:
                return None
            owners[insets] = child
            continue
        target = _parse_hex_rgb(items[child].get("fill_color", ""))
        if target is None or np.ptp(target) >= 36:
            return None
        strokes = _parallel_strokes(pixels, boxes[child], owners == parent)
        if strokes is None:
            return None
        owners[strokes] = child
    return materialize_masks(owners, regions, work, "group")


def materialize_masks(owners, regions, work, prefix):
    # Only near-white paper remains. Partition it at native scale; the renderer
    # intersects every mask with its own Lanczos-scaled source-content predicate.
    nearest = ndimage.distance_transform_edt(
        owners == 0, return_distances=False, return_indices=True
    )
    owners = owners[nearest[0], nearest[1]]
    result = []
    for i, region in enumerate(regions, 1):
        path = work / f"{prefix}-{i}.png"
        Image.fromarray((owners == i).astype(np.uint8) * 255).save(path, compress_level=1)
        result.append(
            dict(
                id=region["id"],
                kind=region["kind"],
                description=region["description"],
                pixel_mode="all",
                mask=str(path.resolve()),
            )
        )
    return result
