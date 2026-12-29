"""Local measurements for a whole-board visual review and a bounded geometry correction."""

from pathlib import Path

import cv2
import numpy as np

from . import pixel_cache
from .component_recovery import recover_components
from .exhausted_mapping import _partition
from .repeated_markers import joined_tip, moving_point
from .text_triage import confirmed_typos


def corroborate_lettering(path, design, landmarks):
    """Retest a disputed caption on the measured line if its provider box was clipped."""
    missing = set(landmarks.get("verify_visually", []))
    candidates = {}
    for line in landmarks.get("unmatched_lines", []):
        actual = line["observed_text"]
        matches = [
            t["id"]
            for t in design["texts"]
            if t["id"] in missing
            and not t.get("embedded_in")
            and len(t["text"]) == len(actual)
            and sum(a != b for a, b in zip(actual, t["text"], strict=False)) == 1
        ]
        if len(matches) != 1:
            continue
        (key,) = matches
        x, y, w, h = line["bounds"]
        if min(x, y, 1000 - x - w, 1000 - y - h) < 2:
            continue
        box = dict(x=x - 2, y=y - 2, width=w + 4, height=h + 4)
        candidates.setdefault(key, []).append((actual, box))
    unique = {key: entries[0] for key, entries in candidates.items() if len(entries) == 1}
    if not unique:
        return []
    # The existing word verifier needs independent full-line readings at two
    # margins and a high-confidence reading of the isolated differing word.
    boxes = [{"id": key, "boxes": [box]} for key, (_, box) in unique.items()]
    return [
        finding
        for finding in confirmed_typos(path, design, boxes)
        if finding["observed"] == unique[finding["element_id"]][0]
    ]


def interior_landmarks(path: Path, captions: dict) -> dict:
    """Locate fills and internal strokes independently of the outer connected silhouettes."""
    rgb = pixel_cache.rgb(path)
    h, w = rgb.shape[:2]
    # Chromatic interiors survive where a dark line connects two otherwise disjoint figures.
    low = np.minimum(np.minimum(rgb[..., 0], rgb[..., 1]), rgb[..., 2])
    high = np.maximum(np.maximum(rgb[..., 0], rgb[..., 1]), rgb[..., 2])
    pigment = (high - low > 35).view(np.uint8)
    dark = (high < 100).view(np.uint8)
    # Only omit OCR lettering from the stroke *hints*. Never change the image or its masks.
    for line in captions.get("measured_lines", []):
        x, y, width, height = line["bounds"]
        left, top = round(x * w / 1000), round(y * h / 1000)
        right, bottom = round((x + width) * w / 1000), round((y + height) * h / 1000)
        dark[max(0, top - 2) : bottom + 2, max(0, left - 2) : right + 2] = 0

    def measure(binary, *, strokes):
        _, labels, stats, _ = pixel_cache.components(binary)
        result = []
        for index in np.argsort(-stats[1:, 4], kind="stable") + 1:
            x, y, dx, dy, area = (int(k) for k in stats[index])
            if area < 48 or len(result) >= 24:
                break
            box = [
                round(x * 1000 / w, 1),
                round(y * 1000 / h, 1),
                round(dx * 1000 / w, 1),
                round(dy * 1000 / h, 1),
            ]
            if strokes:
                # A short stroke through a fill is a separate component on this plane.
                # Ignore large outer borders. They are covered by the silhouette inventory.
                if max(dx, dy) < 20 or min(dx, dy) > max(dx, dy) * 0.45:
                    continue
                result.append(box)
            else:
                roi = np.s_[y : y + dy, x : x + dx]
                color = cv2.mean(rgb[roi], (labels[roi] == index).view(np.uint8))
                result.append(
                    [*box, "#{:02x}{:02x}{:02x}".format(*tuple(round(v) for v in color[:3]))]
                )
        return result

    return {
        "interpretation": (
            "Measured x,y,width,height in 0..1000. Fills include mean RGB. Use these as interior "
            "landmarks when outer outlines touch. Keep repeated marks, contents, and connector tips "
            "on the correct cue. If a later cue adds details inside an earlier figure, select only "
            "those details. A shared silhouette does not establish shared ownership."
        ),
        "fills": measure(pigment, strokes=False),
        "strokes": measure(dark, strokes=True),
    }


def _rectangles(region):
    for box in region.get("boxes", []):
        x, y = box["x"], box["y"]
        yield x, y, x + box["width"], y + box["height"]
    for polygon in region.get("polygons", []):
        xs, ys = polygon[::2], polygon[1::2]
        if xs and ys:
            yield min(xs), min(ys), max(xs), max(ys)


def occluded_point(png, scene, design, regions, work):
    """Require two independent assignments to agree except for a proven moving point."""
    point = moving_point(design["graphics"])
    if (
        not point
        or scene.get("claims_risk") != "low"
        or any(g["kind"] != "illustration" for g in design["graphics"])
        or any(t.get("embedded_in") for t in design["texts"])
        or any(len(r.get("boxes", [])) != 1 or r.get("polygons") for r in regions)
    ):
        return None
    by_id = {r["id"]: r for r in regions}
    key = point["id"]
    box = next(_rectangles(by_id[key]))
    x, y, right, bottom = box
    parents = [
        r["id"]
        for r in regions
        if r["kind"] == "graphic"
        for left, top, end, base in _rectangles(r)
        if left < x and top < y and end > right and base > bottom
    ]
    if len(parents) != 1:
        return None
    host = parents[0]
    ordered = [by_id[g["id"]] for g in design["texts"] + design["graphics"]]
    # First isolate the entire stroke without the nested selector. Every
    # component must resolve here, including all independent labels.
    whole = recover_components(png, [r for r in ordered if r["id"] != key], design, work)
    if not whole:
        return None
    parts = _partition(png, ordered, set(), design, work)
    if len(parts) != len(ordered):
        return None
    split = joined_tip(png, dict(scene=scene, design=design), parts, work, point_box=box)
    if not split:
        return None
    revised, count = split
    # The seed partition is never evidence on its own. Reject even one
    # changed pixel outside the uniquely separated parent and point.
    masks = {r["id"]: pixel_cache.mask(r["mask"]) for r in revised}
    for region in whole:
        rid = region["id"]
        merged = masks[rid] | masks[key] if rid == host else masks[rid]
        if not np.array_equal(merged, pixel_cache.mask(region["mask"])):
            return None
    return revised, count


def correction_ids(annotation, diagnostic):
    """Scope only when every reported geometric problem can be attributed to known regions."""
    if not annotation["artwork_ok"] or annotation["artwork_issues"] or diagnostic["invalid_ids"]:
        return []
    regions = annotation["regions"]
    affected = set(diagnostic["empty_ids"])
    # All selectors implicated in a real collision must be revised together.
    for conflict in diagnostic["overlaps"]:
        if conflict["core_px"]:
            affected.update(conflict["ids"])
    uncovered = diagnostic["uncovered"]
    for island in uncovered["core_islands"]:
        if island.get("combined") or not island["bounds"]:
            return []
        left, top, right, bottom = island["bounds"]
        # The diagnostic is measured at 1080p, the provider reports normalized coordinates.
        # Include both sides of a seam, with room for one unit of coordinate rounding.
        touching = {
            r["id"]
            for r in regions
            for x, y, end_x, end_y in _rectangles(r)
            if max(x - right, left - end_x, y - bottom, top - end_y) <= 1
        }
        if not touching:
            return []
        affected.update(touching)
    if not affected or len(affected) == len(regions):
        return []
    return [r["id"] for r in regions if r["id"] in affected]
