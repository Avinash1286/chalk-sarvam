from __future__ import annotations

import unicodedata
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
from PIL import Image

from ..storyboard.core import HEADING_CENTER_TOLERANCE, PlanError, json_hash
from . import pixel_cache
from .image_scene import ImageSceneRenderer, darkest_channel


def measured_selectors(annotation: dict, design: dict) -> tuple[list[dict], list[str]]:
    """Keep usable measurements without accepting unknown, duplicate or reclassified IDs."""
    regions, invalid = [], []
    for kind in ("texts", "graphics"):
        for item in design[kind]:
            found = [r for r in annotation["regions"] if r["id"] == item["id"]]
            subset = {"texts": [], "graphics": [], kind: [item]}
            try:
                regions.extend(
                    checked_region_selectors({"regions": found}, subset, verify_text=False)
                )
            except PlanError:
                invalid.append(item["id"])
    return regions, invalid


def ownership_diagnostics(
    image: Path, annotation: dict, design: dict, size: tuple[int, int]
) -> dict:
    """Report all conflicting pairs and all gaps, even when the renderer stops on the first."""
    from .local_inspect import CORE_INK_THRESHOLD

    regions, invalid = measured_selectors(annotation, design)

    width, height = size
    rgb, content = pixel_cache.board(image).rgb_content(size)
    core = darkest_channel(rgb) < CORE_INK_THRESHOLD
    # Only validated geometric selectors from the annotation enter this pass.
    # Use the renderer's own rounding, polygon, dark-ink and fringe rules.
    canvas = SimpleNamespace(width=width, height=height, source=rgb, content=content)

    def normalized(x, y, w, h):
        return (
            [
                round(1000 * x / width, 2),
                round(1000 * y / height, 2),
                round(1000 * (x + w) / width, 2),
                round(1000 * (y + h) / height, 2),
            ]
            if w
            else None
        )

    def stats(mask):
        return dict(
            px=int(mask.sum()),
            core_px=int((mask & core).sum()),
            bounds=normalized(*cv2.boundingRect(mask.view(np.uint8))),
        )

    covered = np.zeros_like(content)
    overlaps, empty_ids = [], []
    for kind in ("text", "graphic"):
        masks = {}
        earlier = np.zeros_like(content)
        for region in regions:
            if region["kind"] != kind:
                continue
            rid = region["id"]
            mask = ImageSceneRenderer._selector(canvas, region)
            if kind == "graphic":
                mask &= ~covered  # All text wins over every graphic.
            if not (mask & core).any():
                empty_ids.append(rid)
            if (mask & earlier).any():
                for other, selected in masks.items():
                    shared = selected & mask
                    if shared.any():
                        overlaps.append(dict(ids=[other, rid], **stats(shared)))
            masks[rid] = mask
            earlier |= mask
        covered |= earlier
    gaps = ~covered & content
    missing = gaps & core
    _, labels, components, _ = pixel_cache.components(missing)
    order = np.argsort(-components[1:, 4], kind="stable") + 1
    # Bound the correction prompt on noisy pages. Preserve the remaining dots
    # as a single measured extent instead of dropping them from the totals.
    islands = []
    for idx in order[:24]:
        x, y, w, h, area = components[idx].tolist()
        islands.append(dict(px=area, bounds=normalized(x, y, w, h)))
    if len(order) > 24:
        islands.append(dict(combined=len(order) - 24, **stats(np.isin(labels, order[24:]))))
    return dict(
        bounds_format="left,top,right,bottom (0..1000)",
        overlaps=overlaps,
        empty_ids=empty_ids,
        invalid_ids=invalid,
        uncovered=dict(**stats(gaps), core_islands=islands),
    )


def renderer_ink_bands(image: Path, output_size: tuple[int, int]) -> list[dict]:
    """Bound ink at playback scale and expose clear gutters for the coordinate producer."""
    from .image_scene import BACKGROUND_THRESHOLD

    width, height = output_size
    rgb = pixel_cache.rgb(image, output_size)
    # Include the renderer's two-pixel fringe conservatively before calling any gap clear.
    strong = (darkest_channel(rgb) < BACKGROUND_THRESHOLD).view(np.uint8)
    occupied = cv2.dilate(strong, np.ones((5, 5), dtype=np.uint8))

    def spans(projection):
        ink = np.flatnonzero(projection)
        if not ink.size:
            return []
        distances = np.diff(ink)
        cuts = np.flatnonzero(distances > max(4, round(projection.size * 0.006)))
        # A dense page can have many narrow gaps. Keep its largest 12 and
        # merge the remaining intervals, so every occupied pixel stays represented.
        if len(cuts) > 12:
            cuts = np.sort(cuts[np.argsort(-distances[cuts], kind="stable")[:12]])
        return [(int(group[0]), int(group[-1]) + 1) for group in np.split(ink, cuts + 1)]

    def normalized(start, end, length):
        return [round(1000 * start / length, 2), round(1000 * end / length, 2)]

    return [
        {
            "y": normalized(top, bottom, height),
            "x_spans": [
                normalized(left, right, width)
                for left, right in spans(occupied[top:bottom].any(axis=0))
            ],
        }
        for top, bottom in spans(occupied.any(axis=1))
    ]


def source_ink_geometry(image: Path) -> dict:
    """Measure connected ink in the source PNG to anchor the reviewer's coordinates."""
    from .local_inspect import CORE_INK_THRESHOLD

    rgb = pixel_cache.rgb(image)
    height, width = rgb.shape[:2]
    ink = darkest_channel(rgb) < CORE_INK_THRESHOLD
    _, _, stats, _ = pixel_cache.components(ink)
    components = sorted(stats[1:].tolist(), key=lambda item: (-item[4], item[1], item[0]))
    return {
        "coordinate_system": "Normalized x, y, width, height (0..1000). Measured on original PNG.",
        "interpretation": "Largest connected ink components, in descending ink area. Each may be one glyph, "
        "part of a graphic, or several touching items. Inspect the source, group all matching "
        "components and allow antialias margins. These boxes are evidence, not semantic masks.",
        "total_components": len(components),
        "components": [
            {
                "bounds": [
                    round(x / width * 1000, 2),
                    round(y / height * 1000, 2),
                    round(w / width * 1000, 2),
                    round(h / height * 1000, 2),
                ],
                "ink_area_px": area,
            }
            for x, y, w, h, area in components[:64]
        ],
    }


def selector_context(scene, design):
    """Give the coordinate producer identification and expected lettering; the reviewer receives the full design."""

    def inventory(items, keys):
        return [{key: item[key] for key in keys if key in item} for item in items]

    version = scene.get("illustration_version", 0)
    graphic_fields = ("id", "kind", "description", "bounds", "source_id", "destination_id")
    if version >= 10:
        graphic_fields += ("arrow_route",)
    return {
        # Prior paid requests must retain their exact body on resume.
        **({"geometry_format": "keyed-v1"} if version >= 9 else {}),
        **({"check_placement": True} if version >= 10 else {}),
        "scene": {key: scene[key] for key in ("id", "title") if key in scene},
        "design": {
            "graphics": inventory(design.get("graphics", []), graphic_fields),
            "texts": inventory(design.get("texts", []), ("id", "text", "bounds", "embedded_in")),
        },
        "selector_plan_sha256": json_hash({"scene": scene, "design": design}),
    }


_TYPOGRAPHY_EQUIV = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u02bc": "'",
        "\u2032": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
        "\u2026": "...",
    }
)


def _norm_observed_text(text: str) -> str:
    # Compare canonical spellings while preserving case and scientific subscripts.
    normalized = unicodedata.normalize("NFC", text)
    return " ".join(normalized.translate(_TYPOGRAPHY_EQUIV).split())


def restored_caption_matches(expected: str, observed: str) -> bool:
    """Allow one pair of decorative outer quotes on a restored caption only."""
    label = _norm_observed_text(expected)
    actual = _norm_observed_text(observed)
    return bool(label) and actual in {label, f'"{label}"', f"'{label}'"}


class PaintedTextMismatch(PlanError):
    def __init__(self, region_id, expected, observed):
        super().__init__(f"Artwork text mismatch for {region_id}")
        self.region_id = region_id
        self.expected = expected
        self.observed = observed


def _normalize_polygon(polygon: list[float], max_points: int = 250) -> list[list[float]]:
    """Validate and, if overly dense, Douglas-Peucker simplify a flat [x1,y1,...] polygon."""
    if len(polygon) < 6 or len(polygon) % 2:
        raise PlanError("Measured polygons need at least 3 (x, y) point pairs")
    pairs = [[float(polygon[i]), float(polygon[i + 1])] for i in range(0, len(polygon), 2)]
    if len(pairs) <= max_points:
        return pairs
    pts = np.array(pairs, dtype=np.float32).reshape(-1, 1, 2)
    for eps in (0.5, 1.0, 2.0, 4.0, 8.0, 16.0, 32.0):
        approx = cv2.approxPolyDP(pts, eps, closed=True).reshape(-1, 2)
        if 3 <= len(approx) <= max_points:
            return [[round(float(x), 2), round(float(y), 2)] for x, y in approx]
    stride = max(1, (len(pairs) + max_points - 1) // max_points)
    reduced = pairs[::stride][:max_points]
    if len(reduced) < 3:
        raise PlanError("Measured polygons need at least 3 (x, y) point pairs")
    return reduced


def checked_region_selectors(
    annotation: dict, design: dict, *, verify_text: bool = True
) -> list[dict]:
    """Validate a parsed annotation's IDs, literal transcription and selected source geometry."""
    expected = {v["id"]: ("graphic", v) for v in design["graphics"]}
    expected.update({v["id"]: ("text", v) for v in design["texts"]})
    ids = [v["id"] for v in annotation["regions"]]
    if len(ids) != len(set(ids)) or set(ids) != set(expected):
        raise PlanError("Actual-image annotation must cover every design ID exactly once")
    regions = []
    for value in annotation["regions"]:
        kind, element = expected[value["id"]]
        if value["kind"] != kind:
            raise PlanError("Annotation changed a text/graphic classification")
        if (
            verify_text
            and kind == "text"
            and _norm_observed_text(value["observed_text"]) != _norm_observed_text(element["text"])
        ):
            raise PaintedTextMismatch(value["id"], element["text"], value["observed_text"])
        if kind == "graphic" and (value["pixel_mode"] != "all" or value["observed_text"]):
            raise PlanError("Graphic regions must contain art, with full-color ownership")
        if not value["boxes"] and not value["polygons"]:
            raise PlanError("Every actual-image region needs a measured selector")
        region = {k: value[k] for k in ("id", "kind", "pixel_mode", "description")}
        # A standalone word owns its whole lettering, including gray antialias
        # pixels. Filtering to dark ink is meaningful only for a glyph embedded
        # in a colored diagram. The renderer and visual reviewer still check the
        # resulting selectors against the actual source.
        if kind == "text" and not element["embedded_in"]:
            region["pixel_mode"] = "all"
        if value["boxes"]:
            for box in value["boxes"]:
                if box["x"] + box["width"] > 1000 or box["y"] + box["height"] > 1000:
                    raise PlanError("Measured region extends outside the canvas")
            region["boxes"] = value["boxes"]
        if value["polygons"]:
            region["polygons"] = [_normalize_polygon(polygon) for polygon in value["polygons"]]
        regions.append(region)
    return regions


def separate_caption_gutters(image: Path, regions: list[dict], size: tuple[int, int]) -> list[dict]:
    """Trim only near-white overlap between two standalone, separately measured labels.

    A textured page can trigger the renderer's content threshold inside an
    otherwise empty gutter. Require both the native and the Lanczos canvases
    to have no lettering in either strip removed by the shared cut.
    """
    result = list(regions)
    labels = []
    for i, region in enumerate(regions):
        if (
            region["kind"] == "text"
            and region["pixel_mode"] == "all"
            and len(region.get("boxes", [])) == 1
            and not region.get("polygons")
        ):
            box = dict(region["boxes"][0])
            result[i] = {**region, "boxes": [box]}
            labels.append(box)

    def clear(canvas, box, axis, edge, cut):
        # Use the same edge rounding as the renderer on each canvas.
        rows = canvas if axis == "y" else canvas.transpose(1, 0, 2)
        cross, length = ("x", "width") if axis == "y" else ("y", "height")
        x0 = round(box[cross] * rows.shape[1] / 1000)
        x1 = round((box[cross] + box[length]) * rows.shape[1] / 1000)
        outer = round(edge * rows.shape[0] / 1000)
        middle = round(cut * rows.shape[0] / 1000)
        strip = rows[max(0, min(outer, middle - 2)) : max(outer, middle + 2), x0:x1]
        # Same neutral paper bound as the local mapper. A minimum of 245
        # on every channel also bounds each pixel's channel spread to 10.
        return strip.size and strip.min() >= 245

    canvases = None
    for a, b in combinations(labels, 2):
        if any(
            min(a[k] + a[w], b[k] + b[w]) <= max(a[k], b[k])
            for k, w in (("x", "width"), ("y", "height"))
        ):
            continue
        for axis, span in (("y", "height"), ("x", "width")):
            first, second = sorted((a, b), key=lambda box: box[axis])
            start, end = second[axis], first[axis] + first[span]
            if first[axis] == start or end >= start + second[span]:
                continue
            if canvases is None:
                source = pixel_cache.board(image)
                canvases = (source.rgb(), source.rgb(size))
            cut = (start + end) / 2
            if all(
                clear(c, first, axis, end, cut) and clear(c, second, axis, start, cut)
                for c in canvases
            ):
                first[span] = cut - first[axis]
                second[span] -= cut - start
                second[axis] = cut
                break
    return result


def separate_nested_strokes(image: Path, regions: list[dict], work: Path) -> list[dict]:
    """Partition independently cued dark strokes inside a colored graphic.

    Require one distinct, detached ink component per measured box, and a
    unique enclosing graphic. Never assign the colored rectangle between
    strokes to the later cue.
    """
    graphics = [
        r
        for r in regions
        if r["kind"] == "graphic" and r.get("boxes") and not r.get("polygons") and not r.get("mask")
    ]
    for child in graphics:
        if len(child["boxes"]) < 2:
            continue
        parents = [
            r
            for r in graphics
            if len(r["boxes"]) == 1
            and all(
                r["boxes"][0][k] < b[k] and b[k] + b[w] < r["boxes"][0][k] + r["boxes"][0][w]
                for b in child["boxes"]
                for k, w in (("x", "width"), ("y", "height"))
            )
        ]
        if len(parents) != 1:
            continue
        parent = parents[0]
        rgb = pixel_cache.rgb(image)
        h, w = rgb.shape[:2]

        def edges(box, h=h, w=w):
            return (
                round(box["x"] * w / 1000),
                round(box["y"] * h / 1000),
                round((box["x"] + box["width"]) * w / 1000),
                round((box["y"] + box["height"]) * h / 1000),
            )

        left, top, right, bottom = edges(parent["boxes"][0])
        dark = np.maximum(np.maximum(rgb[..., 0], rgb[..., 1]), rgb[..., 2]) < 160
        _, labels, stats, centers = pixel_cache.components(dark)
        chosen = set()
        for box in child["boxes"]:
            x0, y0, x1, y1 = edges(box)
            candidates = []
            ids, counts = np.unique(labels[y0:y1, x0:x1], return_counts=True)
            for idx, count in zip(ids, counts, strict=False):
                x, y, width, height, area = stats[idx]
                cx, cy = centers[idx]
                if (
                    idx
                    and count > area / 2
                    and x0 <= cx < x1
                    and y0 <= cy < y1
                    and left < x
                    and x + width < right
                    and top < y
                    and y + height < bottom
                ):
                    candidates.append(idx)
            if len(candidates) != 1 or candidates[0] in chosen:
                break
            chosen.add(candidates[0])
        else:
            strokes = np.isin(labels, list(chosen))
            ring = (
                cv2.dilate(strokes.view(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
                & ~strokes
            )
            if not ring.any() or np.median(np.ptp(rgb[ring], axis=1)) < 36:
                continue
            masks = {}
            for region, mask in ((child, strokes), (parent, ~strokes)):
                path = work / f"nested-{region['id']}.png"
                Image.fromarray(mask.astype(np.uint8) * 255).save(path)
                masks[region["id"]] = {**region, "mask": str(path.resolve())}
            del masks[child["id"]]["boxes"]
            return [masks.get(r["id"], r) for r in regions]
    return regions


def separated_component_masks(image: Path, regions: list[dict], work: Path) -> list[dict]:
    """Resolve uncertain gutters using independent whole shapes on the source.

    Each foreground contour needs a unique majority anchor in the supplied
    selectors. Disallow nested labels, crossed drawings, and orphaned marks.
    Every caption is independently transcribed from its resulting mask.
    """
    from .local_inspect import CORE_INK_THRESHOLD

    if any(
        r["pixel_mode"] != "all" or r.get("polygons") or len(r.get("boxes", [])) != 1
        for r in regions
    ):
        raise PlanError("Complex selector requires measured ownership")
    core = (darkest_channel(pixel_cache.rgb(image)) < CORE_INK_THRESHOLD).view(np.uint8)
    height, width = core.shape
    boxes = []
    for region in regions:
        box = region["boxes"][0]
        boxes.append(
            (
                round(box["x"] * width / 1000),
                round(box["y"] * height / 1000),
                round((box["x"] + box["width"]) * width / 1000),
                round((box["y"] + box["height"]) * height / 1000),
            )
        )
    contours, _ = cv2.findContours(core, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours or len(contours) > 1200:
        raise PlanError("Ambiguous component inventory")
    owners = np.zeros_like(core)
    objects = set()
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        matches = []
        for i, (left, top, right, bottom) in enumerate(boxes, 1):
            dx = max(0, min(right, x + w) - max(left, x))
            dy = max(0, min(bottom, y + h) - max(top, y))
            if 2 * dx * dy > w * h:
                matches.append(i)
        if len(matches) != 1:
            raise PlanError("Ink contour has no unique selector")
        owner = matches[0]
        if regions[owner - 1]["kind"] == "graphic" and w * h >= 20:
            if owner in objects:
                raise PlanError("Multiple independent shapes require measured selectors")
            objects.add(owner)
        cv2.drawContours(owners, [contour], -1, owner, cv2.FILLED)
    if np.any((core > 0) & (owners == 0)):
        raise PlanError("Unassigned ink after component separation")
    result = []
    for i, region in enumerate(regions, 1):
        mask = owners == i
        if not mask.any() or (region["kind"] == "graphic" and i not in objects):
            raise PlanError("Missing independently measured source shape")
        path = work / f"component-{i}.png"
        Image.fromarray(mask.astype(np.uint8) * 255).save(path)
        item = dict(region, mask=str(path.resolve()))
        del item["boxes"]
        result.append(item)
    return result


class FragmentedTexture(PlanError):
    def __init__(self, region_id: str):
        self.region_id = region_id
        super().__init__("Scene has excessive fragmented texture; request a clean white background")


def inspect_ownership(
    image: Path,
    regions: list[dict],
    work: Path,
    size: tuple[int, int] = (1920, 1080),
    *,
    allow_fragmented: bool = False,
) -> tuple[ImageSceneRenderer, dict]:
    # One-frame dummy reveals exercise the renderer's real ownership checks
    # without tracing. These temporary events never become the movie timeline.
    events = [
        {
            "region_id": v["id"],
            "action": "show" if v["kind"] == "text" else "reveal",
            "start_frame": 0,
            "end_frame": 0 if v["kind"] == "text" else 1,
        }
        for v in regions
    ]
    scene = {"image": str(image.resolve()), "regions": regions, "frame_count": 3}
    renderer = ImageSceneRenderer(scene, events, *size, 30, work)
    components = {}
    for region in regions:
        mask = renderer.masks[region["id"]]
        count = cv2.connectedComponents(mask.view(np.uint8), connectivity=8)[0] - 1
        components[region["id"]] = count
        if count > 1200 and not allow_fragmented:
            raise FragmentedTexture(region["id"])
    if not np.array_equal(renderer.render_rgb(1), renderer.source):
        raise PlanError("Complete source image was not reconstructed exactly")
    return renderer, {
        "all_source_ink_owned": True,
        "overlapping_ink": False,
        "final_source_identity": True,
        "component_counts": components,
        "region_count": len(regions),
        "output_size": list(size),
    }


def measure_heading(renderer: ImageSceneRenderer, design: dict, alignment: str) -> dict:
    """Measure the horizontal anchor of the actual dark letters inside the reviewed title mask."""
    title = next(item for item in design["texts"] if item["relative_size"] == "title")
    mask = renderer.masks[title["id"]]
    # A full-width selector may legitimately include white or near-white paper.
    x, y, width, height = cv2.boundingRect(mask.view(np.uint8))
    patch = renderer.source[y : y + height, x : x + width]
    dark = np.maximum(np.maximum(patch[..., 0], patch[..., 1]), patch[..., 2]) < 160
    letters = mask[y : y + height, x : x + width] & dark
    columns = np.flatnonzero(letters.any(axis=0)) + x
    if not columns.size:
        raise PlanError(f"Main heading {title['id']!r} has no measured dark lettering")
    width = renderer.source.shape[1]
    left, right = int(columns[0]), int(columns[-1]) + 1
    box = title["bounds"]
    targets = {"left": box["x"] / 1000, "center": 0.5, "right": (box["x"] + box["width"]) / 1000}
    edges = {"left": left, "center": (left + right) / 2, "right": right}
    delta = edges[alignment] - targets[alignment] * width
    return {
        "element_id": title["id"],
        "alignment": alignment,
        "canvas_width_px": width,
        "letter_left_px": left,
        "letter_right_exclusive_px": right,
        "target_anchor_px": targets[alignment] * width,
        "offset_px": delta,
        "passed": abs(delta) <= max(1, width * HEADING_CENTER_TOLERANCE),
    }


def heading_correction(measurement: dict) -> str:
    return (
        f"Artwork correction required: the actual painted main heading is offset "
        f"{measurement['offset_px']:+.1f}px from its {measurement['alignment']} target "
        f"(canvas width {measurement['canvas_width_px']}px). Shift the heading horizontally "
        f"{-measurement['offset_px']:+.1f}px on that canvas. Preserve every other word and drawing."
    )


def filter_selector_issues(issues: list[str]) -> tuple[list[str], list[str]]:
    """Enforce in code that selector-stage annotations only block on literal text, missing items or ownership."""
    import re

    kept, dropped_polish = [], []
    cosmetic = re.compile(
        r"\b(?:stroke|thickness|pixel[s]? thick|near[- ]white|off[- ]white|rgb\b|channel minima|"
        r"tonal variation|mottl\w*|#(?:[0-9a-f]{3}|[0-9a-f]{6})\b|heading band|y=\d|vertical span|"
        r"normalized y|inset|margin)\b",
        re.I,
    )
    structural = re.compile(
        r"^(?:OWNERSHIP|SCRIPT|TIMELINE)\s*:|\b(?:misspell\w*|typo|reads\s+['\"]|missing\s+(?:label|object|text|item|glyph)|"
        r"unmapped|cannot map|overlap\w*|embedded|wrong\s+(?:word|letter|text|spelling))\b",
        re.I,
    )
    for note in issues:
        if structural.search(note):
            kept.append(note)
        elif cosmetic.search(note):
            dropped_polish.append(note)
        else:
            kept.append(note)
    return kept, dropped_polish
