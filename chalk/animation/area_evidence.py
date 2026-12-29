"""Measure only explicitly quantified, flat, single-color rectangular panels."""

import re
from pathlib import Path

import cv2
import numpy as np

from . import pixel_cache

_AMOUNT = re.compile(r"(?<![\d.\-])(\d{1,3}(?:\.\d+)?)\s*(%|/\s*\d{1,3}\b)")
_CLAUSE = re.compile(r"[.;](?=\s|$)")
_PAINT = re.compile(r"\b(?:fill(?:ed|s|ing)?|shad(?:ed|ing|e)|colou?red|cover(?:s|ed)?)\b", re.I)
_SHAPE = re.compile(r"\b(?:square|rectangle|rectangular)\b", re.I)


def _box(item):
    b = item.get("bounds")
    if not isinstance(b, dict):
        return None
    values = [b.get(k) for k in ("x", "y", "width", "height")]
    if not all(isinstance(v, (float, int)) and 0 <= v <= 1000 for v in values):
        return None
    x, y, w, h = values
    if w and h:
        return x + w / 2, y + h / 2, w, h
    return None


def _ratio(match):
    number, units = match.groups()
    total = 100 if units == "%" else int(units[1:])
    return float(number) / total if total else 0


def _request(g, texts):
    color = g.get("fill_color")
    box = _box(g)
    if not box or not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        return None
    details = g.get("internal_details") or []
    if not isinstance(details, list) or not isinstance(g.get("description"), str):
        return None
    lines = _CLAUSE.split(
        ". ".join([g["description"], *(s for s in details if isinstance(s, str))])
    )
    if not _SHAPE.search(g["description"]) or not any(map(_PAINT.search, lines)):
        return None
    values = []
    for line in lines:
        if _PAINT.search(line) and not re.search(
            r"\b(?:opacity|width|height|scale|white fill|not|never)\b", line, re.I
        ):
            values.extend(_ratio(m) for m in _AMOUNT.finditer(line))
    # A bare fraction directly under this panel is an independent check.
    x, y, w, h = box
    for t in texts:
        if not isinstance(t, dict) or not isinstance(t.get("text"), str):
            continue
        label, pos = _AMOUNT.fullmatch(t["text"].strip()), _box(t)
        if (
            label
            and pos
            and (
                t.get("embedded_in") == g["id"]
                or (abs(pos[0] - x) < w * 0.15 and 0 <= pos[1] - y - h / 2 <= 0.3 * h)
            )
        ):
            values.append(_ratio(label))
    if not values or min(values) <= 0 or max(values) > 1 or max(values) - min(values) > 0.01:
        return None
    return box, values[0]


def _panels(rgb):
    height, width = rgb.shape[:2]
    dark = cv2.inRange(rgb, (0, 0, 0), (115, 115, 115))
    contours, _ = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if min(w, h) < 80 or cv2.contourArea(c) < 0.95 * w * h:
            continue
        if len(cv2.approxPolyDP(c, 0.012 * cv2.arcLength(c, True), True)) != 4:
            continue
        pad = round(min(w, h) * 0.032)
        yield (
            (
                (x + w / 2) * 1000 / width,
                (y + h / 2) * 1000 / height,
                w * 1000 / width,
                h * 1000 / height,
            ),
            rgb[y + pad : y + h - pad, x + pad : x + w - pad],
        )


def _matches(box, panel):
    x, y, w, h = box
    u, v, a, b = panel
    return (
        abs(x - u) < w * 0.32
        and abs(y - v) < h * 0.32
        and 0.55 < a / w < 1.9
        and 0.55 < b / h < 1.9
    )


def _extend_cell(clause, ink, paint, x, y):
    """Name the missing cell only when an actual 2x2 grid supports the plan."""
    vertical, horizontal = abs(x[ink] - 0.5) < 0.032, abs(y[ink] - 0.5) < 0.032
    if (vertical | horizontal).mean() < 0.93 or min(vertical.mean(), horizontal.mean()) < 0.25:
        return None
    intended = set(re.findall(r"\b(top|bottom)[- ](left|right)\b", clause.lower()))
    if len(intended) != 2:
        return None
    filled = []
    for row, row_mask in (("top", y < 0.5), ("bottom", y > 0.5)):
        for col, col_mask in (("left", x < 0.5), ("right", x > 0.5)):
            coverage = paint[row_mask & col_mask].mean()
            if coverage > 0.85:
                filled.append((row, col))
            elif coverage > 0.06:
                return None
    if len(filled) != 1 or filled[0] not in intended:
        return None
    existing = filled[0]
    missing = (intended - {existing}).pop()
    if existing[0] != missing[0] and existing[1] != missing[1]:
        return None
    edge = missing[0] if existing[0] != missing[0] else missing[1]
    return (
        f"Keep the {'-'.join(existing)} cell filled. Paint the entire empty {'-'.join(missing)} "
        f"cell the same color, from the center divider to the {edge} edge."
    )


def _location(desc, ink, paint, expected):
    """Resolve a diagonal from actual ink and the already painted side."""
    clause = next((s.strip() + "." for s in _CLAUSE.split(desc) if _PAINT.search(s)), None)
    if expected == 0.5 and ink.sum() >= min(ink.shape) * 0.3:
        y, x = np.indices(ink.shape, dtype=np.float32) + 0.5
        y /= ink.shape[0]
        x /= ink.shape[1]
        for delta, slope in (
            (y - x, "top-left to bottom-right"),
            (y + x - 1, "top-right to bottom-left"),
        ):
            if (np.abs(delta[ink]) < 0.032).mean() > 0.93 and np.ptp(y[ink]) > 0.8:
                below = (delta[paint] > 0).mean()
                if below > 0.94 or below < 0.06:
                    side = "below" if below > 0.94 else "above"
                    return f"Fill the entire triangle {side} the existing diagonal ({slope}), right to all three corners."
                return None
        if clause:
            return _extend_cell(clause, ink, paint, x, y) or clause
    return clause


def _measure(crop, g, expected):
    color = g["fill_color"]
    ref = cv2.cvtColor(np.uint8([[list(bytes.fromhex(color[1:]))]]), cv2.COLOR_RGB2HSV)[0, 0]
    if ref[1] < 55 or ref[2] < 100:
        return None
    hue, sat, val = cv2.split(cv2.cvtColor(crop, cv2.COLOR_RGB2HSV))
    distance = np.abs(hue.astype(np.int16) - int(ref[0]))
    paint = (np.minimum(distance, 180 - distance) < 11) & (sat >= 42) & (val >= 90)
    blank = (val >= 224) & (sat < 25)
    if (
        paint.mean() < 0.045
        or (paint | blank).mean() < 0.92
        or ((sat >= 50) & ~paint).mean() > 0.015
    ):
        return None
    measured = float(paint.sum() / (paint | blank).sum())
    if abs(measured - expected) < 0.12:
        return None
    location = _location(g["description"], (val < 192) & (sat < 65), paint, expected)
    if not location:
        return None
    return dict(
        element_id=g["id"],
        measured=measured,
        expected=expected,
        instruction=f"Make {color} cover {expected:.2%} of the panel interior, now {measured:.0%}. {location} Preserve the outline, all dividers and labels. Leave the other regions white.",
    )


def area_findings(png: Path, design: dict) -> list[dict]:
    """Report only one-to-one matches with a large discrepancy in painted area."""
    if not isinstance(design, dict) or not isinstance(design.get("graphics"), list):
        return []
    texts = design.get("texts", [])
    if not isinstance(texts, list):
        return []
    requests = {}
    for g in design["graphics"]:
        if not isinstance(g, dict) or g.get("kind") != "illustration":
            continue
        if not isinstance(g.get("id"), str) or not g["id"] or g["id"] in requests:
            return []
        if request := _request(g, texts):
            requests[g["id"]] = (g, *request)
    if not requests:
        return []
    panels = list(_panels(pixel_cache.rgb(png)))
    results = []
    for g, box, expected in requests.values():
        matches = [(p, crop) for p, crop in panels if _matches(box, p)]
        if len(matches) != 1:
            continue
        p, crop = matches[0]
        if sum(_matches(b, p) for _, b, _ in requests.values()) != 1:
            continue
        if finding := _measure(crop, g, expected):
            results.append(finding)
    return results
