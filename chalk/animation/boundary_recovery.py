"""Extend measured reveal boxes across small clipped edges on an immutable board."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .image_scene import BACKGROUND_THRESHOLD, ImageSceneError


def _outer_boxes(regions, width, height):
    boxes = {}
    for index, region in enumerate(regions, 1):
        if region.get("pixel_mode", "all") == "dark":
            continue  # An embedded letter stays inside its measured parent graphic.
        if (
            region.get("mask")
            or region.get("polygons")
            or region.get("polygon")
            or len(region.get("boxes", [])) != 1
        ):
            raise ImageSceneError("Boundary recovery requires one measured box per outer object.")
        box = region["boxes"][0]
        boxes[index] = (
            round(box["x"] * width / 1000),
            round(box["y"] * height / 1000),
            round((box["x"] + box["width"]) * width / 1000),
            round((box["y"] + box["height"]) * height / 1000),
        )
    graphics = [box for index, box in boxes.items() if regions[index - 1]["kind"] == "graphic"]
    return {
        index: (x_left, t, r, b)
        for index, (x_left, t, r, b) in boxes.items()
        if regions[index - 1]["kind"] == "graphic"
        or not any(gl <= x_left and gt <= t and r <= gr and b <= gb for gl, gt, gr, gb in graphics)
    }


def _owners(boxes, ink):
    owners = np.zeros(ink.shape, dtype=np.int32)
    for index, (left, top, right, bottom) in boxes.items():
        view = owners[top:bottom, left:right]
        selected = ink[top:bottom, left:right]
        if not selected.any() or view[selected].any():
            raise ImageSceneError("Outer box has no isolated ink or crosses another owner.")
        view[selected] = index
    return owners


def _split_gutter(xs, ys, first, second, boxes, rgb):
    """Use the middle of an already measured neutral strip bounded by facing boxes."""
    for axis, along, across in ((0, xs, ys), (1, ys, xs)):
        a, b = sorted((first, second), key=lambda index: boxes[index][axis])
        end, start = boxes[a][axis + 2], boxes[b][axis]
        low = max(boxes[a][1 - axis], boxes[b][1 - axis])
        high = min(boxes[a][3 - axis], boxes[b][3 - axis])
        if not (
            end < start
            and np.all((along >= end) & (along < start) & (across >= low) & (across < high))
        ):
            continue
        # Test the full intervening stripe on the affected rows/columns. A
        # colored connector or a third dark stroke prevents this division.
        stripe = (
            rgb[np.unique(across), end:start] if axis == 0 else rgb[end:start, np.unique(across)]
        )
        if stripe.min() < 235 or np.ptp(stripe, axis=2).max() > 18:
            break
        cut = (end + start) // 2
        return np.where(along < cut, a, b)
    raise ImageSceneError("Two candidate owners lack a verified neutral gutter.")


def _component_groups(component_ids):
    order = np.argsort(component_ids, kind="stable")
    indices = component_ids[order]
    for positions in np.split(order, np.flatnonzero(np.diff(indices)) + 1):
        yield component_ids[positions[0]], positions


def recover_boundaries(
    image: Path, regions: list[dict], output_size: tuple[int, int]
) -> tuple[list[dict], dict]:
    """Recover a small, evidenced omission; keep every previously owned ink pixel in place.

    Only the measured outer rectangles may grow. Protected embedded letter
    selectors pass through unchanged. The caller runs the real renderer and
    validates the recovered selectors before committing them to the job.
    """
    width, height = output_size
    with Image.open(image) as original:
        rgb = np.asarray(original.convert("RGB").resize(output_size, Image.Resampling.LANCZOS))
    darkest = np.minimum(np.minimum(rgb[:, :, 0], rgb[:, :, 1]), rgb[:, :, 2])
    strong = darkest < BACKGROUND_THRESHOLD
    cross = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    ink = strong | (
        (cv2.dilate(strong.view(np.uint8), cross, iterations=2) != 0) & (darkest != 255)
    )
    boxes = _outer_boxes(regions, width, height)
    owners = _owners(boxes, ink)
    ys, xs = np.where(ink & (owners == 0))
    if not len(xs) or len(xs) > max(12, ink.sum() * 0.05):
        raise ImageSceneError("No bounded, small ink omission to recover.")
    radius = min(12, max(3, round(min(width, height) * 0.012)))
    candidates = np.zeros((len(boxes), len(xs)), dtype=bool)
    indices = np.asarray(list(boxes), dtype=np.int32)
    for row, (left, top, right, bottom) in enumerate(boxes.values()):
        candidates[row] = (
            (xs >= left - radius)
            & (xs < right + radius)
            & (ys >= top - radius)
            & (ys < bottom + radius)
        )
    counts = candidates.sum(axis=0)
    if np.any((counts < 1) | (counts > 2)):
        raise ImageSceneError("Unassigned ink lacks a unique nearby measured edge or facing pair.")
    assigned = indices[np.argmax(candidates, axis=0)]
    pairs = np.flatnonzero(counts == 2)
    if len(pairs):
        first, second = np.sort(np.where(candidates[:, pairs].T)[1].reshape(-1, 2), axis=1).T
        for a, b in np.unique(np.column_stack((first, second)), axis=0):
            affected = pairs[(first == a) & (second == b)]
            assigned[affected] = _split_gutter(
                xs[affected], ys[affected], indices[a], indices[b], boxes, rgb
            )

    # A separate dark mark can sit just one faint pixel away from a larger
    # object. Resampling fringes alone cannot prove ownership of that mark.
    solid_missing = np.flatnonzero(darkest[ys, xs] < 235)
    if len(solid_missing):
        _, cores, core_stats, _ = cv2.connectedComponentsWithStats(
            (darkest < 235).view(np.uint8), connectivity=8
        )
        for cid, positions in _component_groups(cores[ys[solid_missing], xs[solid_missing]]):
            pixels = solid_missing[positions]
            left, top, w, h, area = core_stats[cid]
            local = np.s_[top : top + h, left : left + w]
            seeds = np.unique(owners[local][cores[local] == cid])
            seeds = seeds[seeds != 0]
            if len(seeds) != 1 or np.any(assigned[pixels] != seeds[0]) or len(pixels) > 0.1 * area:
                raise ImageSceneError(
                    "Newly claimed paint lacks a unique, substantially covered ink anchor."
                )

    _, components, stats, _ = cv2.connectedComponentsWithStats(ink.view(np.uint8), connectivity=8)
    component_ids = components[ys, xs]
    for cid, subset in _component_groups(component_ids):
        left, top, w, h, area = stats[cid]
        local = np.s_[top : top + h, left : left + w]
        anchors = np.unique(owners[local][components[local] == cid])
        anchors = anchors[anchors != 0]
        added = len(subset)
        samples = rgb[ys[subset], xs[subset]]
        if not len(anchors):
            # Detached resampling fringe is part of renderer ink only when a
            # strong pixel is within two pixels. Reject independently drawn dots.
            if added > 8 or samples.min() < BACKGROUND_THRESHOLD or len(set(assigned[subset])) != 1:
                raise ImageSceneError("An independent ink component has no measured owner.")
        elif (
            added > max(2, 0.1 * area)
            or not np.isin(assigned[subset], anchors).all()
            or (len(anchors) > 1 and (samples.min() < 235 or np.ptp(samples, axis=1).max() > 18))
        ):
            raise ImageSceneError("A clipped ink component lacks sufficiently clear ownership.")

    result = deepcopy(regions)
    enlarged = dict(boxes)
    changes = {}
    for index in np.unique(assigned):
        subset = assigned == index
        yy, xx = ys[subset], xs[subset]
        left, top, right, bottom = boxes[index]
        x_left, t = min(left, int(xx.min())), min(top, int(yy.min()))
        r, b = max(right, int(xx.max()) + 1), max(bottom, int(yy.max()) + 1)
        # Require actual previously owned ink of this object near every
        # added pixel. A near-white island cannot borrow a distant contour.
        patch = np.s_[
            max(0, t - radius) : min(height, b + radius),
            max(0, x_left - radius) : min(width, r + radius),
        ]
        seeds = (owners[patch] == index) & (darkest[patch] < 235)
        distances = cv2.distanceTransform(
            (~seeds).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE
        )
        if np.any(distances[yy - patch[0].start, xx - patch[1].start] > radius):
            raise ImageSceneError("The proposed edge extension lacks nearby anchored paint.")
        enlarged[index] = (x_left, t, r, b)
        result[index - 1]["boxes"] = [
            {
                "x": x_left * 1000 / width,
                "y": t * 1000 / height,
                "width": (r - x_left) * 1000 / width,
                "height": (b - t) * 1000 / height,
            }
        ]
        changes[regions[index - 1]["id"]] = {
            "previous_box_pixels": list(boxes[index]),
            "recovered_box_pixels": [x_left, t, r, b],
            "added_ink": len(xx),
        }
    final = _owners(enlarged, ink)
    if not np.array_equal(final[ys, xs], assigned) or np.any((owners != 0) & (owners != final)):
        raise ImageSceneError("A proposed box changes previously assigned ink.")
    return result, {
        "method": "measured outer boxes with anchored ink and neutral gutters",
        "output_size": list(output_size),
        "recovered_ink_pixels": len(xs),
        "gutter_pixels": len(pairs),
        "owners": changes,
        "enlarged_interfaces": [],
    }
