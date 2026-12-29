"""Corroborate explicit reports of unplanned marks on the unchanged native board."""

import re
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from ..storyboard.core import PlanError
from .annotation import checked_region_selectors
from .image_scene import darkest_channel
from .local_inspect import CORE_INK_THRESHOLD, _detect_text_lines_cv
from .text_triage import _literal, _read, _recognizer


def _location(x, y, width, height):
    return ("upper" if y < height / 3 else "lower" if y > height * 2 / 3 else "middle") + (
        " left" if x < width / 3 else " right" if x > width * 2 / 3 else " center"
    )


def _duplicates(rgb, labels, stats, boxes, texts, reported):
    """Read both copies independently. A truncated box alone cannot establish a duplicate."""
    height, width = labels.shape
    lines = _detect_text_lines_cv(rgb, labels, stats, len(stats))
    findings = []
    for item in texts:
        word = item["text"]
        if (
            len(word) < 2
            or word not in reported
            or item.get("embedded_in")
            or sum(t["text"] == word for t in texts) != 1
        ):
            continue
        key = item["id"]
        left, top, right, bottom = boxes[key]
        kept, outside = {}, {}
        for line in lines:
            x, y, r, b = line["px"]
            if b - y < 10 or line["count"] < 2:
                continue
            cx, cy = (x + r) // 2, (y + b) // 2
            if left <= cx < right and top <= cy < bottom:
                kept[cx, cy] = [rgb[y:b, x:r]]
            elif all(x >= x2 or r <= x1 or y >= y2 or b <= y1 for x1, y1, x2, y2 in boxes.values()):
                outside[cx, cy] = [rgb[y:b, x:r]]
        if len(kept) != 1 or not 1 <= len(outside) <= 8:
            continue
        rows = kept | outside
        try:
            for retry in (False, True):
                rows = {
                    k: rows[k]
                    for k, text, score in _read(_recognizer(), rows, retry)
                    if score >= 0.98 and _literal(text) == _literal(word)
                }
                if not kept.keys() <= rows.keys() or len(rows) != 2:
                    break
            else:
                original = _location(*next(iter(kept)), width, height)
                extra = _location(*(rows.keys() - kept.keys()).pop(), width, height)
                if original != extra:
                    findings.append(
                        dict(
                            element_id=key,
                            observed=f"Unexpected mark duplicate caption “{word}” in the {extra}",
                            expected=f"Remove only this duplicate. Keep the original “{word}” in the {original}.",
                        )
                    )
        except Exception:
            # Optional OCR failures cannot authorize a correction.
            continue
    return findings


def _arrow(mask):
    """Require a level shaft and distinct upper and lower arms converging to a centered tip."""
    h, w = mask.shape
    shaft = mask[:, w // 10 : w // 2]
    if not shaft.any():
        return False
    top, bottom = np.nonzero(shaft)[0][[0, -1]]
    if (
        bottom - top + 1 > h * 0.40
        or abs(top + bottom - h) > h * 0.20
        or not shaft[top : bottom + 1].all(axis=1).any()
    ):
        return False
    upper = np.nonzero(mask[: h // 5])[1]
    lower = np.nonzero(mask[-(h // 5) :])[1]
    tip = np.nonzero(mask[:, -max(2, w // 20) :])[0]
    return (
        upper.size
        and lower.size
        and min(upper.min(), lower.min()) > w / 2
        and max(upper.max(), lower.max()) < w * 0.94
        and tip.size
        and np.max(np.abs(tip - h / 2)) < h * 0.29
    )


def _arrows(rgb, labels, stats, boxes, graphics, report):
    height, width = labels.shape
    connectors = {g["id"] for g in graphics if g["kind"] in {"arrow", "leader_line"}}
    drawings = {g["id"]: boxes[g["id"]] for g in graphics if g["id"] not in connectors}
    named = {name for name in drawings if re.search(rf"\b{re.escape(name)}\b", report)}
    planned = set()
    findings = []
    for cid, (x, y, w, h, _) in enumerate(stats):
        if not cid or h < 14 or not 1.5 * h < w < 7 * h:
            continue
        mask = labels[y : y + h, x : x + w] == cid
        pixels = rgb[y : y + h, x : x + w][mask]
        if pixels.mean() > 80 or np.ptp(pixels, axis=1).mean() > 15:
            continue
        if _arrow(mask):
            direction = "right"
        elif _arrow(mask[:, ::-1]):
            direction = "left"
        else:
            continue
        cy = y + h // 2
        overlap = {
            k
            for k, (x1, y1, x2, y2) in boxes.items()
            if x < x2 and x + w > x1 and y < y2 and y + h > y1
        }
        if overlap:
            # A loosely measured card may overlap a connector's tail. Its
            # shaft center must be inside exactly one measured arrow.
            center = {
                k
                for k, (x1, y1, x2, y2) in boxes.items()
                if x1 <= x + w // 2 < x2 and y1 <= cy < y2
            }
            if len(center) == 1 and center <= connectors:
                planned.update(center)
            continue
        left = [k for k, (_, t, r, b) in drawings.items() if t <= cy < b and 0 < x - r < w]
        right = [
            k for k, (x1, y1, _, y2) in drawings.items() if y1 <= cy < y2 and 0 < x1 - x - w < w
        ]
        if len(left) != 1 or len(right) != 1:
            continue
        a, b = left[0], right[0]
        if any({g.get("source_id"), g.get("destination_id")} == {a, b} for g in graphics):
            continue
        if named and not {a, b} <= named:
            continue
        opposite = "left" if direction == "right" else "right"
        if re.search(rf"\b{opposite}(?:ward|[- ]pointing)\b", report, re.I):
            continue
        place = _location(x + w // 2, cy, width, height)
        order = sum(1 for _, t, r, bottom in drawings.values() if t <= cy < bottom and r <= x)
        findings.append(
            dict(
                element_id=a,
                observed=f"Unexpected mark black {direction}-pointing arrow in the {place}, "
                f"after drawing {order} from the left in that row",
                expected="Remove only this arrow. Keep the two adjacent drawings and all planned connectors intact.",
            )
        )
    if len(findings) > 1 and not re.search(r"\b(arrows|arrow glyphs)\b", report, re.I):
        return []
    return findings if planned == connectors else []


def confirmed_extra_ink(image: Path, annotation: dict, design: dict) -> list[dict]:
    """Never authorize an edit from a selector gap, ambiguous report or low-confidence OCR."""
    reports = [
        note
        for note in annotation["artwork_issues"]
        if re.search(r"\b(extra|duplicate|unplanned|unlabeled|additional)\b", note, re.I)
        and re.search(
            r"\b(unmapped|unassigned|not in the inventory|no (?:matching )?inventory)\b", note, re.I
        )
        and not re.search(
            r"\b(may|might|possible|possibly|unclear|unconfirmed|uncertain|maybe|illegible|"
            r"not (?:an? )?(?:extra|duplicate|additional|unplanned))\b",
            note,
            re.I,
        )
    ]
    if not reports:
        return []
    try:
        regions = checked_region_selectors(annotation, design)
    except PlanError:
        return []
    if any(len(r.get("boxes", [])) != 1 or r.get("polygons") for r in regions):
        return []
    with Image.open(image) as source:
        rgb = np.asarray(source.convert("RGB"))
    ink = darkest_channel(rgb) < CORE_INK_THRESHOLD
    height, width = ink.shape
    boxes = {}
    for r in regions:
        box = r["boxes"][0]
        x, y = box["x"], box["y"]
        left, top = round(width * x / 1000), round(height * y / 1000)
        right, bottom = (
            round(width * (x + box["width"]) / 1000),
            round(height * (y + box["height"]) / 1000),
        )
        if not ink[top:bottom, left:right].any():
            return []
        boxes[r["id"]] = left, top, right, bottom
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink.view(np.uint8), connectivity=8)
    reported = {word for note in reports for word in re.findall(r"""["“']([^"”'\n]+)["”']""", note)}
    findings = _duplicates(rgb, labels, stats, boxes, design["texts"], reported) if reported else []
    arrows = " ".join(note for note in reports if re.search(r"\barrows?\b", note, re.I))
    if arrows:
        findings.extend(_arrows(rgb, labels, stats, boxes, design["graphics"], arrows))
    return findings
