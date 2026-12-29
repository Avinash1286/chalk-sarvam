"""Resolve overlapping measured selectors on the original scene's painted components."""

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from ..storyboard.core import PlanError
from .image_scene import darkest_channel
from .local_inspect import CORE_INK_THRESHOLD, _detect_text_lines_cv, _parse_hex_rgb
from .mask_repair import _selector


def _enclosed_labels(core, labels, area, selectors, ids, parent):
    """Locate a shifted stack of labels inside separate white wells of one graphic.

    Match *all* wells by vertical order and common displacement. Keep only the
    original connected lettering, never the surrounding borders. The caller must
    independently OCR each recovered mask before accepting any assignment.
    """
    boxes = {i: cv2.boundingRect(selectors[i].view(np.uint8)) for i in ids}
    ordered = sorted(ids, key=lambda i: boxes[i][1])
    if any(
        boxes[i][1] + boxes[i][3] > boxes[j][1] for i, j in zip(ordered, ordered[1:], strict=False)
    ):
        raise PlanError("Nested caption selectors do not form separate rows")
    candidates = []
    contours, hierarchy = cv2.findContours(
        (~core).view(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    for contour, node in zip(contours, hierarchy[0] if hierarchy is not None else [], strict=False):
        if node[2] < 0 or node[3] >= 0:
            continue
        x, y, w, h = cv2.boundingRect(contour)
        window = np.s_[y : y + h, x : x + w]
        if not parent[window].all() or not any(
            0.35 * bw <= w <= 2 * bw
            and 0.5 * bh <= h <= 2 * bh
            and abs(x + w / 2 - bx - bw / 2) < bw / 2
            and abs(y + h / 2 - by - bh / 2) <= 2 * bh
            for bx, by, bw, bh in boxes.values()
        ):
            continue
        white = np.zeros((h, w), np.uint8)
        cv2.drawContours(white, [contour], -1, 1, cv2.FILLED, offset=(-x, -y))
        ink = labels[window][white.view(bool)]
        inside, counts = np.unique(ink[ink > 0], return_counts=True)
        if len(inside) and np.array_equal(counts, area[inside]):
            candidates.append((y + h / 2, x + w / 2, inside))
    if len(candidates) != len(ordered):
        raise PlanError("Cannot uniquely pair nested captions with separate white interiors")
    result = {}
    offsets = []
    for i, (cy, cx, ink) in zip(
        ordered, sorted(candidates, key=lambda item: item[0]), strict=False
    ):
        x, y, w, h = boxes[i]
        if abs(cx - x - w / 2) > w / 2 or abs(cy - y - h / 2) > 2 * h:
            raise PlanError("Nested caption group is outside its measured selectors")
        offsets.append(cy - y - h / 2)
        result[i] = ink
    if np.ptp(offsets) > min(box[3] for box in boxes.values()) / 2:
        raise PlanError("Nested caption rows lack a consistent measured offset")
    return result


def _enclosed_fill(rgb, parent, selector, item):
    """Separate a closed, distinctly colored inset from a touching host outline."""
    target = _parse_hex_rgb(item.get("fill_color", ""))
    if not target or np.ptp(target) < 36:
        raise PlanError("Nested graphic needs a distinct painted fill")
    x, y, w, h = cv2.boundingRect(selector.view(np.uint8))
    # A marker line disconnects the interior from the surrounding colored
    # material even if its dark stroke touches a line belonging to the host.
    light = rgb.max(axis=2) > 110
    _, ids, stats, centers = cv2.connectedComponentsWithStats(light.view(np.uint8))
    candidates = []
    for idx, (left, top, width, height, area) in enumerate(stats[1:], 1):
        cx, cy = centers[idx]
        if (
            not 0.4 * w <= width <= 1.5 * w
            or not 0.4 * h <= height <= 1.5 * h
            or abs(cx - x - w / 2) > w
            or abs(cy - y - h / 2) > 1.5 * h
            or area < 0.45 * width * height
            or not parent[top : top + height, left : left + width].all()
        ):
            continue
        pixels = rgb[ids == idx].astype(np.int16)
        if (np.abs(pixels - target).max(axis=1) <= 45).mean() >= 0.85:
            candidates.append(idx)
    if len(candidates) != 1:
        raise PlanError(
            "Nested graphic has no unique enclosed fill matching its selector and color"
        )
    contours, _ = cv2.findContours(
        (ids == candidates[0]).view(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )
    inset = np.zeros_like(ids, np.uint8)
    cv2.drawContours(inset, contours, -1, 1, cv2.FILLED)
    # Include the internal detail and the measured, continuous dark perimeter.
    # Stop at host material, even when the outline joins other linework.
    radius = max(3, round(min(w, h) * 0.18))
    distance = cv2.distanceTransform(1 - inset, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    rings = np.ceil(distance).astype(np.int32)
    counts = np.bincount(rings.ravel())
    dark = np.bincount(rings[~light], minlength=len(counts))
    ratios = dark[1 : radius + 1] / np.maximum(1, counts[1 : radius + 1])
    end = np.flatnonzero(ratios < 0.65)
    if not end.size or end[0] < 2 or ratios[0] < 0.95:
        raise PlanError("Nested graphic lacks a closed, measurable dark outline")
    result = inset.view(bool) | ((rings <= end[0] + 1) & ~light)
    if np.any(result & ~parent):
        raise PlanError("Inset crosses the measured outer graphic")
    return result


def _complete_clipped_rows(rgb, labels, stats, regions, selectors, matches, texts):
    """Extend clipped standalone caption selectors only across their own measured row.

    Vertical drift can leave less than half of every letter in a selector.
    Require a unique line within its horizontal extent and actual ink contact
    or a common vertical displacement corroborated by another empty selector.
    Never take pixels already assigned to another caption or illustration.
    The caller still checks every recovered caption against its literal text.
    """
    lines = _detect_text_lines_cv(rgb, labels, stats, len(stats))
    used = np.logical_or.reduce(list(matches.values()))
    displaced = []
    for i in texts:
        region = regions[i - 1]
        if len(region.get("boxes", [])) != 1 or region.get("polygons"):
            continue
        left, top, width, height = cv2.boundingRect(selectors[i].view(np.uint8))
        empty = not labels[top : top + height, left : left + width].any()
        candidates = []
        for line in lines:
            x, y, right, bottom = line["px"]
            gap = max(top - bottom, y - top - height)
            if (
                line["count"] >= 2
                and left <= x < right <= left + width
                and (gap < 0 or (empty and gap <= (bottom - y) / 2))
            ):
                candidates.append(line)
        if len(candidates) != 1:
            continue
        x, y, right, bottom = candidates[0]["px"]
        window = np.s_[y:bottom, x:right]
        ids, counts = np.unique(labels[window], return_counts=True)
        ink = ids > 0
        if not np.array_equal(stats[ids[ink], 4], counts[ink]):
            continue
        components = ids[ink]
        if used[components].all() or any(
            mask[window].any() for j, mask in selectors.items() if j != i
        ):
            continue
        if np.any(selectors[i][window] & (labels[window] > 0)):
            matches[i][components] = True
        elif empty and not used[components].any():
            displaced.append((i, top, y, bottom - y, components))
    # An isolated empty box can mean a missing label. Only recover a whole
    # shifted row when separate glyph groups corroborate the same displacement.
    for i, top, y, h, components in displaced:
        if any(
            i != j
            and abs(other_top - top) <= min(h, other_h) / 3
            and abs(other_y - y) <= min(h, other_h) / 3
            and (top - y) * (other_top - other_y) > 0
            and not np.intersect1d(components, other).size
            for j, other_top, other_y, other_h, other in displaced
        ):
            matches[i][components] = True


def separate_caption_paper(
    image: Path, regions: list[dict], design: dict, region_id: str, size: tuple
) -> bool:
    """Limit the graphic's paper fringe to its side of a verified caption gutter.

    Nearest-ink assignment can extend a wide illustration down past its narrow
    label. Use the measured midpoint only on the same cue. Reject the entire
    adjustment if it would touch lettering, color or strokes at either scale.
    """
    graphic = next((g for g in design["graphics"] if g["id"] == region_id), None)
    if not graphic or graphic["kind"] != "illustration" or not graphic.get("beat_id"):
        return False
    beat = graphic["beat_id"]
    captions = [t for t in design["texts"] if t.get("beat_id") == beat]
    if (
        len(captions) != 1
        or captions[0].get("embedded_in")
        or captions[0].get("relative_size") == "title"
        or sum(g.get("beat_id") == beat for g in design["graphics"]) != 1
    ):
        return False
    files = {r["id"]: r.get("mask") for r in regions}
    drawing, caption = files.get(region_id), files.get(captions[0]["id"])
    if not drawing or not caption:
        return False
    with Image.open(image) as src, Image.open(drawing) as a, Image.open(caption) as b:
        if a.size != src.size or b.size != src.size:
            return False
        rgb = src.convert("RGB")
        first, second = np.array(a.convert("L")), np.array(b.convert("L"))
    dark = darkest_channel(np.asarray(rgb))
    core = dark < CORE_INK_THRESHOLD
    x, y, w, h = cv2.boundingRect(((first > 127) & core).view(np.uint8))
    left, top, width, _ = cv2.boundingRect(((second > 127) & core).view(np.uint8))
    if not w or not width or top <= y + h or not x <= left + width / 2 <= x + w:
        return False
    paper = first.copy()
    paper[: (y + h + top) // 2] = 0
    moved = paper > 127
    if not moved.any() or dark[moved].min() < 245 or second[moved].any():
        return False
    scaled = np.asarray(Image.fromarray(paper).resize(size, Image.Resampling.NEAREST)) > 127
    if (
        not scaled.any()
        or darkest_channel(np.asarray(rgb.resize(size, Image.Resampling.LANCZOS)))[scaled].min()
        < 245
    ):
        return False
    first[moved] = 0
    second[moved] = 255
    Image.fromarray(first).save(drawing, compress_level=1)
    Image.fromarray(second).save(caption, compress_level=1)
    return True


def _repeated_marks(rgb, labels, stats, assignment, unmatched, graphics, selectors):
    """Recognize a clipped group by matching its paint and silhouettes to intact peers.

    Only accept repeated, isolated marks past one illustration's edge. Each
    needs two independent neighbors *already* assigned to that illustration.
    A recovered mark never becomes evidence for the next one.
    """
    if len(unmatched) < 2 or not set(selectors).issubset(assignment):
        return False

    def sample(idx):
        x, y, w, h, _ = stats[idx]
        ink = labels[y : y + h, x : x + w] == idx
        tone = np.median(rgb[y : y + h, x : x + w][ink], axis=0)
        shape = cv2.resize(ink.astype(np.float32), (16, 16), interpolation=cv2.INTER_AREA)
        return tone, shape

    owner = None
    for idx in unmatched:
        x, y, w, h, area = map(int, stats[idx])
        span = max(w, h)
        if min(w, h) < 8 or min(w, h) < 0.8 * span or span > labels.shape[0] / 24:
            return False
        patch = np.s_[max(y - span, 0) : y + h + span, max(x - span, 0) : x + w + span]
        near = [i for i, sel in selectors.items() if sel[patch].any()]
        if (
            len(near) != 1
            or near[0] not in graphics
            or owner not in (None, near[0])
            or selectors[near[0]][y : y + h, x : x + w].any()
        ):
            return False
        owner = near[0]
        if stats[assignment == owner, 4].max() < 50 * area:
            return False
        tone, shape = sample(idx)
        peers = 0
        for j in np.flatnonzero(assignment == owner):
            a, b, width, height, _ = stats[j]
            if (
                not 0.65 * w <= width <= 1.5 * w
                or not 0.65 * h <= height <= 1.5 * h
                or np.hypot(a - x, b - y) > 4 * span
                or not selectors[owner][b : b + height, a : a + width].all()
            ):
                continue
            color, profile = sample(j)
            if np.max(np.abs(color - tone)) < 20 and np.mean(np.abs(profile - shape)) < 0.18:
                peers += 1
        if peers < 2:
            return False
    assignment[unmatched] = owner
    return True


def anchored_component_masks(
    image: Path, regions: list[dict], design: dict, work: Path, *, allow_marks=False
) -> list[dict]:
    """Partition intact native components with unique majority selector anchors.

    Unlike an outer silhouette, a connected stroke can distinguish lettering
    inside a bubble and multiple separated strokes owned by a single graphic.
    Ambiguous cores, absent ids, dark embedded glyphs and uncovered ink fail.
    """
    if any(r.get("pixel_mode") != "all" or r.get("mask") for r in regions):
        raise PlanError("Component ownership requires measured full-color selectors")
    with Image.open(image) as source:
        rgb = np.asarray(source.convert("RGB"))
    core = darkest_channel(rgb) < CORE_INK_THRESHOLD
    height, width = core.shape
    n, labels, stats, _ = cv2.connectedComponentsWithStats(core.view(np.uint8))
    if not 1 < n <= 1201:
        raise PlanError("Ambiguous ink component inventory")
    selectors = {i: _selector(r, width, height) for i, r in enumerate(regions, 1)}
    areas = stats[:, 4]
    matches = {
        i: np.bincount(labels[mask], minlength=n) * 2 > areas for i, mask in selectors.items()
    }
    drawings = {item["id"]: item for item in design["graphics"]}
    graphics = {i for i, r in enumerate(regions, 1) if r["kind"] == "graphic"}
    texts = set(selectors) - graphics
    nested = {}
    for i in graphics:
        parents = [p for p in graphics - {i} if not np.any(selectors[i] & ~selectors[p])]
        if parents:
            if len(parents) != 1 or not np.any(selectors[parents[0]] & ~selectors[i]):
                raise PlanError("Ambiguous enclosing graphic")
            nested[i] = parents[0]
    outer = graphics - nested.keys()
    # A displaced text box can point into a photograph or the row above it.
    # Resolve the whole group only within one independently measured host.
    for p in outer:
        group = [i for i in texts if not np.any(selectors[i] & ~selectors[p])]
        if any(not matches[i][1:].any() for i in group):
            wells = _enclosed_labels(core, labels, areas, selectors, group, selectors[p])
            for i, ids in wells.items():
                matches[i][:] = False
                matches[i][ids] = True
    if not np.logical_or.reduce(list(matches.values()))[1:].all():
        _complete_clipped_rows(rgb, labels, stats, regions, selectors, matches, texts)
    assignment = np.zeros(n, dtype=np.uint16)
    unmatched = []
    for idx in range(1, n):
        anchors = [i for i in texts if matches[i][idx]] or [i for i in outer if matches[i][idx]]
        if not anchors:
            # A faint one- or two-pixel edge artifact can cross the core
            # threshold. Leave it for the normal fringe pass. Real marks,
            # interior specks and competing selectors still need review.
            x, y, w, h, area = stats[idx]
            if (
                area <= 2
                and (x == 0 or x + w == width)
                and (y == 0 or y + h == height)
                and rgb[y : y + h, x : x + w].min() >= 220
            ):
                continue
            if (
                allow_marks
                and not nested
                and not any(t.get("embedded_in") for t in design["texts"])
            ):
                unmatched.append(idx)
                continue
        if len(anchors) != 1:
            raise PlanError("Connected ink has no unique majority selector")
        assignment[idx] = anchors[0]
    if unmatched and not _repeated_marks(
        rgb, labels, stats, assignment, unmatched, outer, selectors
    ):
        raise PlanError("Connected ink has no unique majority selector")
    owners = assignment[labels]
    for child, parent in nested.items():
        item = drawings[regions[child - 1]["id"]]
        inset = _enclosed_fill(rgb, selectors[parent], selectors[child], item)
        if np.any(inset & core & (owners != parent)):
            raise PlanError("Enclosed fill would steal separately cued paint")
        owners[inset & core] = child
    result = []
    for i, region in enumerate(regions, 1):
        mask = owners == i
        if not mask.any():
            raise PlanError(f"No independently measured ink for {region['id']}")
        path = work / f"anchor-{i}.png"
        Image.fromarray(mask.astype(np.uint8) * 255).save(path, compress_level=1)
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
