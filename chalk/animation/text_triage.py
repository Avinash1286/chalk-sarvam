"""Read the actual caption masks before accepting a locally mapped board.

Only the recognition model is needed. Uncertain readings defer to the usual
selector. A single OCR reading never authorizes an edit.
"""

from __future__ import annotations

import re
from dataclasses import replace
from functools import cache
from hashlib import sha256
from pathlib import Path

import cv2
import numpy as np

from ..lettering import locate_text, uses_indic_layout
from . import pixel_cache
from .annotation import _norm_observed_text
from .local_inspect import CORE_INK_THRESHOLD, LocalInspectionResult, _detect_text_lines_cv


@cache
def _recognizer():
    """The worker process handles one scene at a time. Load only RapidOCR's packaged recognizer."""
    from rapidocr_onnxruntime.ch_ppocr_rec import TextRecognizer
    from rapidocr_onnxruntime.main import DEFAULT_CFG_PATH
    from rapidocr_onnxruntime.utils import read_yaml, update_model_path

    config = update_model_path(read_yaml(DEFAULT_CFG_PATH))["Rec"]
    return TextRecognizer({**config, "intra_op_num_threads": 1, "inter_op_num_threads": 1})


def _lines(image: Path, regions: list[dict], labels: dict) -> dict[str, list[np.ndarray]]:
    """Isolate dark ink in each verified mask, splitting wrapped caption rows."""
    rgb = pixel_cache.rgb(image)
    dark = cv2.inRange(rgb, (0, 0, 0), (149, 149, 149))
    rows = {}
    for region in regions:
        if region["kind"] != "text":
            continue
        mask = pixel_cache.mask(region["mask"])
        if mask.shape != dark.shape:
            raise ValueError("Unexpected selector resolution")
        ink = cv2.bitwise_and(dark, mask)
        ys = np.flatnonzero(ink.max(axis=1) > 127)
        breaks = np.flatnonzero(np.diff(ys) > 3) + 1
        if not ys.size or len(breaks) > 3:
            raise ValueError("Empty or fragmented text selector")
        rows[region["id"]] = []
        bands = np.split(ys, breaks)
        # A detached dot belongs to the same character. Present the intact
        # mark to OCR and still require its exact, high-confidence reading.
        if len(bands) == 2 and labels[region["id"]]["text"].strip() in {"?", "!"}:
            top, dot = bands
            h = top[-1] - top[0] + 1
            if dot[0] - top[-1] <= h * 0.4 and dot[-1] - dot[0] + 1 <= h * 0.5:
                bands = [ys]
        for band in bands:
            xs = np.flatnonzero(ink[band].max(axis=0) > 127)
            box = np.s_[band[0] : band[-1] + 1, xs[0] : xs[-1] + 1]
            patch = np.where(mask[box][:, :, None] > 127, rgb[box], 255)
            h, w = patch.shape[:2]
            if h < 6 or w > 45 * h:
                raise ValueError("Unreliable OCR aspect ratio")
            rows[region["id"]].append(patch)
    return rows


def _read_key(recognizer, line, retry):
    pixels = np.ascontiguousarray(line)
    return recognizer, retry, pixels.shape, pixels.dtype.str, sha256(pixels).digest()


def _read(recognizer, rows, retry=False):
    # Share actual reads, never the expected transcription or its acceptance
    # decision. Changing the pixels or the verification margin forces a new read.
    memo = pixel_cache.ocr_cache()
    batch = []
    positions = []
    results = []
    for lines in rows.values():
        for line in lines:
            key = None
            if memo is not None:
                key = _read_key(recognizer, line, retry)
                if key in memo:
                    results.append(memo[key])
                    continue
            ratio = line.shape[1] / line.shape[0]
            margin = (0.10 if ratio > 4 else 0.17) if retry else 0.24
            pad = max(1, round(line.shape[0] * margin))
            positions.append((len(results), key))
            results.append(None)
            batch.append(
                cv2.copyMakeBorder(
                    line, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(255, 255, 255)
                )
            )
    if batch:
        readings, _ = recognizer(batch)
        if len(readings) != len(batch):
            raise ValueError("Incomplete recognition")
        for (offset, key), reading in zip(positions, readings, strict=True):
            results[offset] = reading
            if memo is not None and len(memo) < 128:
                memo[key] = reading
    index = 0
    for key, lines in rows.items():
        readings = results[index : index + len(lines)]
        index += len(lines)
        text = " ".join(word for word, _ in readings)
        yield key, text, min(float(score) for _, score in readings)


def _literal(value: str) -> str:
    # OCR may return a single Unicode symbol for a degree/unit combination.
    # Do not collapse case, units, spaces, or confusable letters and digits.
    return _norm_observed_text(value.replace("℃", "°C").replace("℉", "°F"))


_MEASUREMENT = re.compile(
    r"[+−-]?\d+(?:[.,]\d+)? ?(?:°{1,2}[CF]|%|mm|cm|m|km|ms|s|g|kg|ml|mL|Hz|V)"
)


def joined_caption_rows(rgb, lines, stats, texts, *, disputed=(), readouts=None):
    """Recover joined-up words and split text on a damaged board.

    Only route the measured glyphs. An adjacent sketch or a match to a suffix
    alone must never move pixels to a different cue.
    """
    captions = {}
    for item in texts:
        text = _literal(item["text"])
        if item.get("embedded_in") or item["id"] == "board_title" or len(text) < 2:
            continue
        captions.setdefault(text, []).append(item["id"])
    if not captions or uses_indic_layout(None, list(captions)) or len(lines) > 32:
        return {}
    known = {int(cid) for line in lines for cid in line["cids"]}
    grouped = {int(cid) for line in lines if line["count"] > 1 for cid in line["cids"]}
    rows, groups = {}, {}
    sx, sy, sw, sh, area = stats.T
    compounds = any(" " in key for key in captions)
    for line in disputed:
        x, y, r, b = line["px"]
        if line["count"] < 2 or b - y < 10:
            continue
        key = (x, y, r, b)
        rows[key] = [rgb[y:b, x:r]]
        groups[key] = line["cids"]
    for line in lines:
        x, y, r, b = line["px"]
        h = b - y
        if not compounds or line["count"] < 2 or h < 10:
            continue
        gap = np.maximum(sx - r, x - (sx + sw))
        adjacent = (
            (gap >= 0)
            & (gap <= h * 0.7)
            & (np.abs((sy * 2 + sh) - (y + b)) <= 0.6 * h)
            & (sh >= 0.6 * h)
            & (sh <= 1.35 * h)
            & (sw >= 0.7 * h)
            & (sw <= 5 * h)
            & (area >= 0.08 * sw * sh)
        )
        for cid in np.flatnonzero(adjacent):
            if not cid or cid in known:
                continue
            left, top = min(x, sx[cid]), min(y, sy[cid])
            right, bottom = max(r, sx[cid] + sw[cid]), max(b, sy[cid] + sh[cid])
            # A cursive word can break into a large connected part and
            # one small suffix. Consider both readings independently. Only
            # an exact match to the complete expected caption can win.
            outside = sx - right if sx[cid] >= r else left - (sx + sw)
            suffix = (
                (outside >= 0)
                & (outside <= h * 0.22)
                & (sy >= y - h * 0.25)
                & (sy + sh <= b + h * 0.3)
                & (sh >= 0.45 * h)
                & (sw <= 2 * h)
                & (area >= 0.08 * sw * sh)
            )
            options = [(left, top, right, bottom, [int(cid)])]
            for extra in np.flatnonzero(suffix):
                if extra and extra not in grouped:
                    options.append(
                        (
                            min(left, sx[extra]),
                            min(top, sy[extra]),
                            max(right, sx[extra] + sw[extra]),
                            max(bottom, sy[extra] + sh[extra]),
                            [int(cid), int(extra)],
                        )
                    )
            for x0, y0, x1, y1, extra_ids in options:
                crop = rgb[y0:y1, x0:x1]
                if (
                    np.count_nonzero(np.ptp(crop, axis=2) > 50)
                    > 0.02 * crop.shape[0] * crop.shape[1]
                ):
                    continue
                key = (x0, y0, x1, y1)
                rows[key] = [crop]
                groups[key] = [*line["cids"], *extra_ids]
    if not rows or len(rows) > 12:
        return {}
    try:
        recognizer = _recognizer()
        matches = {}
        readings = {}
        for retry in (False, True):
            for key, value, confidence in _read(recognizer, rows, retry):
                value = _literal(value)
                ids = captions.get(value, [])
                # Recognize only the shape of an extra printed measurement.
                # Agreement on both margins and independent geometry are
                # needed. Never use this to validate the number or edit it.
                if not ids and readouts and key in readouts and _MEASUREMENT.fullmatch(value):
                    readings.setdefault(key, []).append((value, confidence))
                # OCR may flatten a subscript. Confirm the smaller, lowered
                # last glyph geometrically. Never equate upper/lower indices,
                # a digit with a letter, or change any source lettering.
                if (
                    not ids
                    and value
                    and value[-1] in "0123456789"
                    and len(groups[key]) == len(value)
                ):
                    row = sorted(groups[key], key=sx.__getitem__)
                    if len(row) >= 2:
                        end = row[-1]
                        base = row[-2]
                        if sh[end] < 0.85 * sh[base] and sy[end] + sh[end] > sy[base] + sh[base]:
                            subscript = "₀₁₂₃₄₅₆₇₈₉"[int(value[-1])]
                            ids = captions.get(value[:-1] + subscript, [])
                if len(ids) == 1 and confidence >= 0.90:
                    matches.setdefault(key, []).append(ids[0])
    except Exception:
        return {}
    for key, pair in readings.items():
        if len(pair) == 2:
            (first, p), (second, q) = pair
            if first == second and min(p, q) >= 0.70 and (p + q) / 2 >= 0.80:
                matches[key] = [readouts[key]] * 2
    owners = {}
    for key, ids in matches.items():
        if len(ids) == 2 and ids[0] == ids[1]:
            for cid in groups[key]:
                owners.setdefault(cid, set()).add(ids[0])
    # A contested glyph invalidates its entire row, not just that letter.
    return {
        cid: ids[0]
        for key, ids in matches.items()
        if len(ids) == 2 and ids[0] == ids[1] and all(len(owners[c]) == 1 for c in groups[key])
        for cid in groups[key]
    }


def _wrapped_captions(readings):
    """Yield adjacent lines that could be one centered, two-line caption."""
    for (x, y, right, bottom), top, score in readings:
        if score < 0.80 or not top.strip():
            continue
        for (x2, y2, r2, b2), lower, other in readings:
            if other < 0.80 or not lower.strip() or not 0 <= y2 - bottom <= bottom - y:
                continue
            if abs((x + right) - (x2 + r2)) > 2 * max(bottom - y, b2 - y2):
                continue
            yield (
                (min(x, x2), y, max(right, r2), b2),
                top.strip() + " " + lower.strip(),
                min(score, other),
            )


def _indic_landmarks(image: Path, labels: list[dict]) -> dict:
    """Locate whole lines without treating an Indic layout guess as OCR evidence."""
    heading = next((t["text"] for t in labels if t.get("relative_size") == "title"), None)
    remaining = sorted(
        (t for t in labels if t.get("relative_size") != "title"),
        key=lambda t: (t["bounds"]["x"] + t["bounds"]["width"] / 2, t["bounds"]["y"]),
    )
    rgb = pixel_cache.rgb(image)
    height, width = rgb.shape[:2]
    try:
        lines = locate_text(rgb, heading, [t["text"] for t in remaining], guided=True)
    except (cv2.error, ValueError, RuntimeError):
        # Missing detector evidence cannot invalidate a visual selector.
        return {}
    hints = []
    for name, ink in lines:
        matches = [item["id"] for item in labels if item["text"] == name]
        if len(matches) != 1 or not ink.any():
            continue
        x, y, w, h = cv2.boundingRect(ink.view(np.uint8))
        left, top = int(x * 1000 / width), int(y * 1000 / height)
        right, bottom = (x + w) * 1000 / width, (y + h) * 1000 / height
        bounds = [left, top, int(np.ceil(right)) - left, int(np.ceil(bottom)) - top]
        hints.append(dict(candidate=matches[0], bounds=bounds))
    if not hints:
        return {}
    return dict(
        measured_lines=hints,
        interpretation="Measured line locations. Candidate IDs are layout hints only. Read the lettering visually.",
        verify_visually=[t["id"] for t in labels],
    )


def caption_landmarks(image: Path, design: dict, *, include_wrapped: bool = False) -> dict:
    """Supply independent reading locations to the reviewer. Never approve or edit from OCR alone."""
    labels = [t for t in design["texts"] if not t.get("embedded_in")]
    if uses_indic_layout(None, [t["text"] for t in labels]):
        return _indic_landmarks(image, labels)
    if len(labels) < 2:
        return {}
    rgb = pixel_cache.rgb(image)
    height, width = rgb.shape[:2]
    core = cv2.inRange(rgb, (CORE_INK_THRESHOLD,) * 3, (255,) * 3)
    n, components, stats, _ = pixel_cache.components(cv2.bitwise_not(core))
    lines = _detect_text_lines_cv(rgb, components, stats, n)
    rows = {
        (x, y, r, b): [rgb[y:b, x:r]]
        for line in lines
        for x, y, r, b in [line["px"]]
        if line["count"] >= 2 and b - y >= 10 and r - x <= 45 * (b - y)
    }
    if not rows or len(rows) > 32:
        return {}
    try:
        recognizer = _recognizer()
        memo = pixel_cache.ocr_cache()
        if memo:
            # CV includes the pale fringe. The masked pass uses the exact dark
            # letter extent. Use that extent only if *all* RGB samples match a
            # confident earlier read. Keep the independently measured bounds.
            for row in rows.values():
                line = row[0]
                x, y, w, h = cv2.boundingRect(cv2.inRange(line, (0, 0, 0), (149, 149, 149)))
                if h:
                    tight = line[y : y + h, x : x + w]
                    previous = memo.get(_read_key(recognizer, tight, False))
                    if previous and previous[1] >= 0.80:
                        row[0] = tight
        readings = list(_read(recognizer, rows))
    except Exception:
        return {}
    hints = []
    unmatched = []
    matched = set()
    single_lines = len(readings)
    if include_wrapped:
        readings += list(_wrapped_captions(readings))
    for index, ((x, y, r, b), text, score) in enumerate(readings):
        if score < 0.80 or not text.strip():
            continue
        # A case-insensitive candidate only helps locate the line. The
        # acceptance path still checks literal case, units and punctuation.
        candidates = [
            t["id"] for t in labels if _literal(t["text"]).casefold() == _literal(text).casefold()
        ]
        bounds = [
            round(x * 1000 / width),
            round(y * 1000 / height),
            round((r - x) * 1000 / width),
            round((b - y) * 1000 / height),
        ]
        if index < single_lines and not candidates and score >= 0.98 and len(text.strip()) >= 2:
            unmatched.append(dict(observed_text=text.strip(), bounds=bounds))
        if len(candidates) != 1:
            continue
        matched.add(candidates[0])
        hints.append(dict(candidate=candidates[0], bounds=bounds))
    if len(matched) < 2 and not unmatched:
        return {}
    result = dict(
        measured_lines=hints, verify_visually=[t["id"] for t in labels if t["id"] not in matched]
    )
    if unmatched:
        result["unmatched_lines"] = unmatched
    return result


def _word_disagreement(line, expected, observed):
    """Retest a single substituted letter on the isolated word, without its context."""
    if (
        len(expected) != len(observed)
        or sum(a != b for a, b in zip(expected, observed, strict=False)) != 1
    ):
        return None
    original, actual = expected.split(), observed.split()
    if len(original) != len(actual) or any(
        len(a) != len(b) for a, b in zip(original, actual, strict=False)
    ):
        return None
    index = next(
        (i for i, (a, b) in enumerate(zip(original, actual, strict=False)) if a != b), None
    )
    if index is None or len(actual[index]) < 4 or not actual[index].isalpha():
        return None
    crop = _isolated_word(line, len(actual), index)
    return (crop, actual[index]) if crop is not None else None


def _isolated_word(line, count, index):
    xs = np.flatnonzero(line.max(axis=2).min(axis=0) < 150)
    runs = np.split(xs, np.flatnonzero(np.diff(xs) > line.shape[0] / 4) + 1)
    if len(runs) != count or not runs[index].size:
        return None
    return line[:, runs[index][0] : runs[index][-1] + 1]


def confirmed_typos(image: Path, design: dict, regions: list[dict]) -> list[dict]:
    """Cross-check detached, single-line captions when a selector echoes intended text.

    Require the same substitution at both margins and on the isolated word.
    Never infer a typo from clipped, wrapped, symbolic or ambiguous readings.
    """
    labels = {t["id"]: _literal(t["text"]) for t in design["texts"] if not t.get("embedded_in")}
    rows = {}
    rgb = pixel_cache.rgb(image)
    height, width = rgb.shape[:2]
    for region in regions:
        key = region["id"]
        if (
            key not in labels
            or len(region.get("boxes", [])) != 1
            or region.get("polygons")
            or not labels[key].replace(" ", "").isalpha()
            or " " not in labels[key]
        ):
            continue
        box = region["boxes"][0]
        x, y = box["x"], box["y"]
        patch = rgb[
            round(y * height / 1000) : round((y + box["height"]) * height / 1000),
            round(x * width / 1000) : round((x + box["width"]) * width / 1000),
        ]
        ys, xs = np.nonzero(patch.max(axis=2) < 150)
        if (
            not ys.size
            or ys.min() == 0
            or xs.min() == 0
            or ys.max() + 1 == patch.shape[0]
            or xs.max() + 1 == patch.shape[1]
            or np.diff(ys).max(initial=0) > 3
        ):
            continue
        rows[key] = [patch[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]]
    if not rows:
        return []
    try:
        rec = _recognizer()
        candidates = {}
        for key, raw, score in _read(rec, rows):
            text = _literal(raw)
            if score >= 0.98 and text != labels[key] and text not in labels.values():
                word = _word_disagreement(rows[key][0], labels[key], text)
                if word:
                    candidates[key] = (text, *word)
        if not candidates:
            return []
        repeated = {k: rows[k] for k in candidates}
        words = {
            k: [candidates[k][1]]
            for k, raw, score in _read(rec, repeated, True)
            if score >= 0.98 and _literal(raw) == candidates[k][0]
        }
        return (
            [
                dict(element_id=k, observed=candidates[k][0], expected=labels[k])
                for k, raw, score in _read(rec, words)
                if score >= 0.98 and _literal(raw) == candidates[k][2]
            ]
            if words
            else []
        )
    except Exception:
        # Optional corroboration must never turn OCR failure into a paid edit.
        return []


def _painted_commas(line: np.ndarray, expected: str, actual: str) -> bool:
    """Corroborate a dropped list comma against distinct, descending ink marks."""
    if (
        expected.count(",") < 2
        or not re.fullmatch(r"[A-Za-z]+(?:,? [A-Za-z]+)+", expected)
        or not any(
            expected[: m.start()] + expected[m.end() :] == actual
            for m in re.finditer(",", expected)
        )
    ):
        return False
    count, labels, stats, _ = pixel_cache.components(line.max(axis=2) < 150)
    chars = expected.replace(" ", "")
    if count - 1 != len(chars):
        return False
    # Require one separate glyph per character, including every comma, and
    # a measured inter-word gap exactly where the caption has a space.
    spaces = {m.start() - i for i, m in enumerate(re.finditer(" ", expected))}
    baseline = np.median(stats[1:, 1] + stats[1:, 3] - 1)
    right = 0
    for i, component in enumerate(np.argsort(stats[1:, 0]) + 1):
        x, y, w, h, _ = stats[component]
        if i:
            gap = x - right
            if gap < 1 or (gap > len(line) / 5) != (i in spaces):
                return False
        right = x + w
        if chars[i] == ",":
            glyph = labels[y : y + h, x:right] == component
            if not (
                y < baseline < y + h - 1
                and 0.2 * len(line) <= h <= 0.5 * len(line)
                and w < 0.75 * h
            ):
                return False
            # A full stop has no leftward tail below the writing line.
            upper = np.nonzero(glyph[: h // 2])[1]
            lower = np.nonzero(glyph[-max(1, h // 4) :])[1]
            if lower.mean() >= upper.mean() - w / 10:
                return False
        elif h < len(line) * 0.35:
            return False
    return True


def _verified_omission(line, expected, observed, recognizer):
    """A missing character needs independent readings of the isolated word."""
    if len(expected) != len(observed) + 1:
        return False
    index = next(
        (i for i, (a, b) in enumerate(zip(expected, observed, strict=False)) if a != b),
        len(observed),
    )
    if not expected[index].isalpha() or expected[:index] + expected[index + 1 :] != observed:
        return False
    words = expected.split()
    if len(words) < 2 or len(words) != len(observed.split()):
        return False
    # Project the omitted glyph back to its word using only the line's gaps.
    word_index = expected[:index].count(" ")
    if word_index >= len(words) or len(words[word_index]) < 5 or not words[word_index].isalpha():
        return False
    isolated = _isolated_word(line, len(words), word_index)
    if isolated is None:
        return False
    for retry in (False, True):
        _, spelling, confidence = next(_read(recognizer, {"word": [isolated]}, retry))
        if confidence < 0.95 or _literal(spelling) != words[word_index]:
            return False
    return True


def _verified_numerator(line, expected, observed, recognizer):
    """Recheck an omitted superscript against the isolated painted digits."""
    match = re.search(r"\(([0-9])/([1-9])\)$", expected)
    if not match or observed != expected[: match.start(1)] + expected[match.end(1) :]:
        return False
    _, components, stats, _ = cv2.connectedComponentsWithStats(
        cv2.inRange(line, (0,) * 3, (149,) * 3)
    )
    ids = sorted(range(1, len(stats)), key=lambda i: stats[i, 0])
    if len(ids) < 5:
        return False
    _, num, slash, den, _ = ids[-5:]
    x, y, w, h, _ = stats[num]
    a, b, c, d, _ = stats[den]
    sx, sy, _, sh, _ = stats[slash]
    if not (
        x < sx < a and y + h / 2 < sy + sh / 2 < b + d / 2 and sh > max(h, d) and min(h, d) >= 8
    ):
        return False
    # The solid diagonal must rise from left to right between the digits.
    ys, xs = np.nonzero(components == slash)
    if not (np.ptp(xs) > 2 and np.corrcoef(xs, ys)[0, 1] < -0.7):
        return False
    digits = {num: [line[y : y + h, x : x + w]], den: [line[b : b + d, a : a + c]]}
    for retry in (False, True):
        for (i, text, score), key, glyph in zip(
            _read(recognizer, digits, retry), digits, match.groups(), strict=True
        ):
            if i != key or score < 0.95 or _literal(text) != glyph:
                return False
    return True


def triage_text(
    image: Path, design: dict, local: LocalInspectionResult | None
) -> LocalInspectionResult | None:
    """Keep the map only when every individual cue's lettering can be read."""
    if not local or not local.passed or not local.regions or not design.get("texts"):
        return local
    labels = {t["id"]: t for t in design["texts"]}
    checked = set()
    case_disputes = {}

    def result(reason="", *, available=True):
        unresolved = sorted(labels.keys() - checked)
        stats = {"checked": len(checked), "unresolved_ids": unresolved}
        return replace(
            local,
            passed=not reason,
            regions=None if reason else local.regions,
            verified=None if reason else local.verified,
            reason=reason or local.reason,
            ocr_available=available,
            metrics={**local.metrics, "text_triage": stats},
        )

    if uses_indic_layout(None, [t["text"] for t in labels.values()]):
        return result("Indic text requires visual verification", available=False)
    if local.metrics.get("unassigned_text_lines"):
        return result("Possible extra lettering outside caption masks", available=False)
    try:
        rows = _lines(image, local.regions, labels)
        if rows.keys() != labels.keys():
            return result("Text selectors differ from the caption inventory", available=False)
        recognizer = _recognizer()
        # A second margin helps tightly framed handwriting and unit symbols.
        # Do not vote away confident mismatches. A dropped list comma also
        # requires independent evidence from the isolated ink below.
        for retry in (False, True):
            for key, observed, score in _read(recognizer, rows, retry):
                actual = _literal(observed)
                expected = _literal(labels[key]["text"])
                # A literal match for a long phrase is stronger evidence
                # than a match for a short label or a number with units.
                threshold = (
                    0.80
                    if sum(c.isalpha() for c in expected) >= 8
                    and not any(c.isdigit() for c in expected)
                    else 0.85
                )
                if score >= threshold and (
                    actual == expected
                    or (
                        labels[key].get("relative_size") == "title"
                        and actual in {f'"{expected}"', f"'{expected}'"}
                    )
                ):
                    checked.add(key)
                elif score >= 0.95:
                    if (
                        not retry
                        and len(rows[key]) == 1
                        and (
                            _painted_commas(rows[key][0], expected, actual)
                            or (
                                local.metrics.get("component_review") == "detached_marks"
                                and (
                                    _verified_numerator(rows[key][0], expected, actual, recognizer)
                                    or _verified_omission(
                                        rows[key][0], expected, actual, recognizer
                                    )
                                )
                            )
                        )
                    ):
                        _, spelling, confidence = next(_read(recognizer, {key: rows[key]}, True))
                        if confidence >= 0.95 and _literal(spelling) == expected:
                            checked.add(key)
                            continue
                    return result(f"Check painted lettering for {key} against its caption")
                elif (
                    score >= threshold
                    and actual.upper() == expected
                    and expected.isupper()
                    and " " in expected
                    and len(rows[key]) == 1
                ):
                    # A small handwritten capital can look lowercase in a long
                    # line. Require exact case from the isolated word as well.
                    if not retry:
                        case_disputes[key] = actual
                    elif case_disputes.get(key) == actual:
                        word = _word_disagreement(rows[key][0], expected, actual)
                        if word:
                            _, spelling, confidence = next(
                                _read(recognizer, {key: [word[0]]}, True)
                            )
                            if spelling == word[1].upper() and confidence >= 0.95:
                                checked.add(key)
            if len(checked) == len(labels):
                return result()
            rows = {key: lines for key, lines in rows.items() if key not in checked}
    except Exception:
        # Native OCR failures are never evidence that a caption is missing.
        return result("Local text recognition inconclusive", available=False)
    return result("Check uncertain caption masks: " + ", ".join(sorted(labels.keys() - checked)))
