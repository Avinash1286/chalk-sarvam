"""Re-measure clipped fractions and stacked labels from their source lettering."""

import re
from itertools import combinations

import cv2
import numpy as np

from . import pixel_cache
from .local_inspect import CORE_INK_THRESHOLD, _detect_text_lines_cv
from .text_triage import _literal, _read, _recognizer, caption_landmarks

_STACKS = re.compile(r"[0-9]/[1-9](?:[+=][0-9]/[1-9])*\??")


def _bar(mark):
    x, y, w, h, area = mark
    return w >= 3 * h and area >= 0.55 * w * h


def _number_of_marks(expression):
    # Every digit, slash, and plus is one stroke group. Equals and question
    # marks each have a second disconnected stroke.
    return len(expression) + expression.count("=") + expression.count("?")


def _diagonal(patch, ids, stats, expected):
    """Separate a slanted fraction slash from the bounding boxes of its digits."""
    indices = sorted(range(1, len(stats)), key=lambda i: stats[i, 0])
    numerator, slash, denominator = indices
    _, y, w, h, _ = stats[slash]
    if not (8 <= w < h and stats[numerator, 1] < stats[denominator, 1] < y + h):
        return False
    ys, xs = np.nonzero(ids == slash)
    if np.corrcoef(ys, xs)[0, 1] > -0.94:
        return False
    rows = {}
    for k, i in enumerate(indices):
        x, y, w, h, _ = stats[i]
        crop = np.s_[y : y + h, x : x + w]
        rows[k] = [np.where((ids[crop] == i)[..., None], patch[crop], 255)]
    slash_score = 0
    for retry in (False, True):
        for k, (seen, observed, score) in zip(rows, _read(_recognizer(), rows, retry), strict=True):
            if seen != k or _literal(observed) != expected[k] or (k != 1 and score < 0.95):
                return False
            if k == 1:
                slash_score = max(slash_score, score)
    return slash_score >= 0.95


def _fraction_box(patch, expected, *, framed=True):
    """Require an isolated formula. Read each digit twice.

    The enclosing dark outline is a single connected stroke. Do not consume
    any of it, even if the frame has internal subdivisions.
    """
    height, width = patch.shape[:2]
    dark = cv2.inRange(patch, (0,) * 3, (145,) * 3)
    _, ids, stats, _ = pixel_cache.components(dark)
    frame = None
    if framed:
        frames = np.flatnonzero((stats[:, 2] >= 0.9 * width) & (stats[:, 3] >= 0.9 * height))
        frames = frames[frames != 0]
        if len(frames) != 1:
            return None
        frame = frames[0]
    marks = [tuple(map(int, row)) for i, row in enumerate(stats) if i and i != frame]
    parts = re.findall(r"[0-9]/[1-9]|[=+?]", expected)
    if len(marks) != _number_of_marks(expected):
        return None
    ink = (ids != frame) & (ids > 0) if framed else ids > 0
    left, top, w, ink_height = cv2.boundingRect(ink.view(np.uint8))
    bounds = left - 2, top - 2, left + w + 2, top + ink_height + 2
    x, y, right, bottom = bounds
    if min(x, y, width - right, height - bottom) < 0:
        return None
    if framed and (ids[y:bottom, x:right] == frame).any():
        return None
    # Each stack is one column. Extra, joined, clipped or interleaved glyphs
    # invalidate the measurement instead of disappearing from the formula.
    columns = []
    right = -1
    for mark in sorted(marks):
        x, y, w, h, _ = mark
        if x >= right:
            columns.append([])
        columns[-1].append(mark)
        right = max(right, x + w)
    if len(columns) != len(parts):
        if not framed and len(marks) == 3 and _diagonal(patch, ids, stats, expected):
            return bounds
        return None
    reads = {}
    guides = []
    for part, column in zip(parts, columns, strict=True):
        ordered = sorted(column, key=lambda mark: mark[1])
        if part == "+" and len(ordered) == 1:
            x, y, w, h, _ = ordered[0]
            cross = ink[y : y + h, x : x + w]
            if not (
                0.75 * h <= w <= 1.3 * h
                and cross[h // 2].mean() > 0.85
                and cross[:, w // 2].mean() > 0.85
            ):
                return None
            reads[len(reads), part] = [patch[y : y + h, x : x + w]]
            guides.append(y + h / 2)
            continue
        if len(ordered) != (3 if "/" in part else 2):
            return None
        upper, lower = ordered[0], ordered[-1]
        if upper[1] + upper[3] >= lower[1]:
            return None
        if part == "=":
            if not all(map(_bar, ordered)) or abs(upper[2] - lower[2]) > 0.2 * upper[2]:
                return None
            if abs(upper[0] - lower[0]) > 0.15 * upper[2]:
                return None
            guides.append((upper[1] + upper[3] + lower[1]) / 2)
        elif part == "?":
            x, y, w, h, _ = upper
            if lower[0] < x or lower[0] + lower[2] > x + w or lower[3] > h / 2:
                return None
            reads[len(reads), part] = [patch[y : lower[1] + lower[3], x : x + w]]
        else:
            bar = ordered[1]
            if not _bar(bar) or not (upper[1] + upper[3] < bar[1] < bar[1] + bar[3] < lower[1]):
                return None
            guides.append(bar[1] + bar[3] / 2)
            for digit, (x, y, w, h, _) in zip(part[::2], (upper, lower), strict=True):
                if h < 8 or x < bar[0] or x + w > bar[0] + bar[2]:
                    return None
                reads[len(reads), digit] = [patch[y : y + h, x : x + w]]
    if max(guides) - min(guides) > ink_height * 0.12:
        return None
    rec = _recognizer()
    for retry in (False, True):
        results = _read(rec, reads, retry)
        for key, (seen, observed, score) in zip(reads, results, strict=True):
            if seen != key or score < 0.95 or _literal(observed) != key[1]:
                return None
    return bounds


def _standalone(rgb, x, y, w, h, expected):
    """Search complete ink bands crossing the selector centre, separated by paper."""
    x0, y0 = max(0, x - 4), max(0, y - h)
    patch = rgb[y0 : y + 2 * h, x0 : x + w + 4]
    ink = cv2.inRange(patch, (0,) * 3, (145,) * 3)
    ys = np.flatnonzero(ink.max(axis=1))
    if not len(ys):
        return None
    bands = np.split(ys, np.flatnonzero(np.diff(ys) > 2) + 1)
    center = y - y0 + h / 2
    count = _number_of_marks(expected)
    matches = []
    for i, start in enumerate(bands):
        if start[0] > center:
            break
        for end in bands[i : i + count]:
            if end[-1] - start[0] > 2 * h:
                break
            if end[-1] < center or start[0] < 2:
                continue
            top = int(start[0]) - 2
            bounds = _fraction_box(patch[top : end[-1] + 3], expected, framed=False)
            if bounds:
                left, upper, right, bottom = bounds
                if right - left >= w / 2:
                    matches.append((x0 + left, y0 + top + upper, x0 + right, y0 + top + bottom))
    return matches[0] if len(matches) == 1 else None


def _separate_rows(rgb, labels, box):
    """Resolve two cues pointing to one box. Require two exact independent rows.

    A descender can extend below the top of the adjacent line, so read just
    the connected glyphs for each line. Keep the original pixels for rendering.
    """
    height, width = rgb.shape[:2]
    cx = (box["x"] + box["width"] / 2) * width / 1000
    cy = (box["y"] + box["height"] / 2) * height / 1000
    radius = box["height"] * height / 1000
    paper = cv2.inRange(rgb, (CORE_INK_THRESHOLD,) * 3, (255,) * 3)
    n, components, stats, _ = pixel_cache.components(cv2.bitwise_not(paper))
    rows = {}
    for line in _detect_text_lines_cv(rgb, components, stats, n):
        x, y, right, bottom = line["px"]
        if not (x < cx < right and abs((y + bottom) / 2 - cy) <= 1.5 * radius):
            continue
        if line["count"] < 2 or not 0.5 * radius <= bottom - y <= 1.5 * radius:
            continue
        ink = np.isin(components[y:bottom, x:right], line["cids"])
        patch = np.where(ink[..., None], rgb[y:bottom, x:right], 255)
        dx, dy, w, h = cv2.boundingRect(cv2.inRange(patch, (0,) * 3, (149,) * 3))
        if h >= 10:
            rows[line["px"]] = [patch[dy : dy + h, dx : dx + w]]
    if len(rows) != 2 or len(set(labels.values())) != 2:
        return {}
    readings = {}
    for retry in (False, True):
        result = _read(_recognizer(), rows, retry)
        for key, (bounds, observed, score) in zip(rows, result, strict=True):
            if (
                key != bounds
                or score < 0.95
                or (retry and readings.get(bounds) != _literal(observed))
            ):
                return {}
            readings[bounds] = _literal(observed)
    if set(readings.values()) != set(labels.values()):
        return {}
    return {
        rid: box for rid, text in labels.items() for box, read in readings.items() if read == text
    }


def recover_labels(png, annotation, design):
    """Propose complete boxes only. Normal selector and renderer checks still apply."""
    embedded = [t for t in design["texts"] if t.get("embedded_in")]
    if not annotation["artwork_ok"] or annotation["artwork_issues"]:
        return annotation
    if any(not _STACKS.fullmatch(t["text"].replace(" ", "")) for t in embedded):
        return annotation
    standalone = [
        t
        for t in design["texts"]
        if not embedded and (t["text"] == "=" or _STACKS.fullmatch(t["text"].replace(" ", "")))
    ]
    if not any("/" in t["text"] and ("+" in t["text"] or "=" in t["text"]) for t in standalone):
        standalone = []
    regions = {r["id"]: r for r in annotation["regions"]}
    if any(len(r["boxes"]) != 1 or r["polygons"] for r in regions.values()):
        return annotation
    if len(regions) != len(annotation["regions"]):
        return annotation
    duplicated = [
        (a["id"], b["id"])
        for a, b in combinations((r for r in regions.values() if r["kind"] == "text"), 2)
        if a["boxes"] == b["boxes"]
    ]
    if len(duplicated) != (0 if embedded or standalone else 1):
        return annotation
    rgb = pixel_cache.rgb(png)
    height, width = rgb.shape[:2]
    replacements = {}
    try:
        for item in embedded or standalone:
            rid = item["id"]
            expected = item["text"].replace(" ", "")
            if regions[rid]["observed_text"].replace(" ", "") != expected:
                return annotation
            box = regions[item.get("embedded_in") or rid]["boxes"][0]
            x, y = round(box["x"] * width / 1000), round(box["y"] * height / 1000)
            w, h = round(box["width"] * width / 1000), round(box["height"] * height / 1000)
            if w < 10 or h < 10 or x < 0 or y < 0 or x + w > width or y + h > height:
                return annotation
            if standalone:
                bounds = _standalone(rgb, x, y, w, h, expected)
                if not bounds:
                    return annotation
                replacements[rid] = bounds
                continue
            bounds = _fraction_box(rgb[y : y + h, x : x + w], expected)
            if bounds is None:
                return annotation
            left, top, right, bottom = bounds
            replacements[rid] = (left + x, top + y, right + x, bottom + y)
        # Independently read each detached label too. A clipped title or lower
        # caption can otherwise force another review of a correct formula.
        labels = {t["id"]: t["text"] for t in design["texts"]}
        if duplicated:
            a, b = duplicated[0]
            pair = {key: _literal(labels[key]) for key in (a, b)}
            if any(_literal(regions[key]["observed_text"]) != pair[key] for key in pair):
                return annotation
            replacements = _separate_rows(rgb, pair, regions[a]["boxes"][0])
            if not replacements:
                return annotation
        hints = caption_landmarks(png, design)
        if hints.get("unmatched_lines"):
            return annotation
        rows = {}
        verified = set(replacements)
        for line in hints.get("measured_lines", []):
            key = line["candidate"]
            if key in verified:
                continue
            if key in replacements:
                return annotation
            x, y, w, h = (
                round(v * s / 1000)
                for v, s in zip(line["bounds"], (width, height) * 2, strict=True)
            )
            rows[key] = [rgb[y : y + h, x : x + w]]
            # A formula can sit directly above its caption, with only enough
            # paper between them for the formula's own antialias margin.
            pad = 0 if standalone else 2
            replacements[key] = (x - pad, y - pad, x + w + pad, y + h + pad)
        if replacements.keys() != labels.keys():
            return annotation
        for key, (seen, observed, score) in zip(rows, _read(_recognizer(), rows), strict=True):
            if seen != key or score < 0.90 or _literal(observed) != _literal(labels[key]):
                return annotation
            if _literal(regions[key]["observed_text"]) != _literal(labels[key]):
                return annotation
    except Exception:
        # Missing OCR, malformed region inventories and ambiguous reads are
        # inconclusive. Preserve the original annotation for the reviewer.
        return annotation
    for rid, (x, y, right, bottom) in replacements.items():
        if min(x, y, width - right, height - bottom) < 0:
            return annotation
        box = dict(
            x=x * 1000 / width,
            y=y * 1000 / height,
            width=(right - x) * 1000 / width,
            height=(bottom - y) * 1000 / height,
        )
        regions[rid] = {**regions[rid], "boxes": [box], "observed_text": labels[rid]}
    return {**annotation, "regions": list(regions.values())}
