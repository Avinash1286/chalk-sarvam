"""Propose narrow source-pixel boundary repairs for independent visual review."""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from scipy import ndimage
from scipy.spatial import cKDTree

from .image_scene import BACKGROUND_THRESHOLD, ImageSceneError


def _selector(region: dict, width: int, height: int) -> np.ndarray:
    selected = np.zeros((height, width), dtype=np.uint8)
    for box in region.get("boxes", []):
        left = round(box["x"] * width / 1000)
        right = round((box["x"] + box["width"]) * width / 1000)
        top = round(box["y"] * height / 1000)
        bottom = round((box["y"] + box["height"]) * height / 1000)
        selected[top:bottom, left:right] = 1
    for polygon in region.get("polygons", []):
        points = [
            [min(width - 1, round(x * width / 1000)), min(height - 1, round(y * height / 1000))]
            for x, y in polygon
        ]
        cv2.fillPoly(selected, [np.array(points, dtype=np.int32)], 1)
    return selected.astype(bool)


def _stable_palettes(rgb, owners, selectors):
    """Estimate recurring paint colors from singly owned interior pixels."""
    palettes = {}
    foreground = rgb.min(2) < 225
    for index in selectors:
        stable = cv2.erode((owners == index).astype(np.uint8), np.ones((3, 3), np.uint8)).astype(
            bool
        )
        painted = rgb[stable & foreground]
        if not len(painted):
            painted = rgb[(owners == index) & foreground]
        if len(painted):
            _, inverse, counts = np.unique(
                painted // 16, axis=0, return_inverse=True, return_counts=True
            )
            common = np.argsort(-counts)[:8]
            palettes[index] = np.array(
                [
                    np.median(painted[inverse == b], axis=0)
                    for b in common
                    if counts[b] >= 0.015 * len(painted)
                ]
            )
    return palettes


def _mixed_material_owner(observed, a, b):
    """Return which side of the immediately adjacent material pair contributes more."""
    delta = a[:, None, :] - b[None, :, :]
    strength = np.max(np.abs(delta), axis=2)
    ratio = ((observed - b[None, :, :]) * delta).sum(2) / np.maximum(1, (delta * delta).sum(2))
    residual = np.abs(observed - (b[None, :, :] + ratio[:, :, None] * delta)).max(2)
    residual[(ratio < 0.08) | (ratio > 0.92) | (strength < 38)] = np.inf
    match = np.unravel_index(np.argmin(residual), residual.shape)
    if residual[match] <= 14:
        return 0 if ratio[match] >= 0.5 else 1
    # A contact on the outer contour can additionally include white
    # canvas coverage. Fit the two pigments plus white and retain
    # only physically valid, locally supported mixing coefficients.
    ca, cb = 255.0 - a[:, None, :], 255.0 - b[None, :, :]
    q = 255.0 - observed
    aa, bb, ab = (ca * ca).sum(2), (cb * cb).sum(2), (ca * cb).sum(2)
    aq, bq = (ca * q).sum(2), (cb * q).sum(2)
    det = aa * bb - ab * ab
    da = np.where(det > 1, det, 1)
    wa, wb = (aq * bb - bq * ab) / da, (bq * aa - aq * ab) / da
    residual = np.abs(q - wa[:, :, None] * ca - wb[:, :, None] * cb).max(2)
    residual[(det <= 1) | (wa < 0.005) | (wb < 0.005) | (wa + wb > 1.05) | (strength < 30)] = np.inf
    match = np.unravel_index(np.argmin(residual), residual.shape)
    if residual[match] <= 10:
        return 0 if wa[match] >= wb[match] else 1
    return None


def _interface_sheet(rgb, count, owners, selectors, regions, directory):
    height, width = rgb.shape[:2]
    # Review true source pixels and both owners at full detail at disputed
    # interfaces. These diagnostic crops never enter the director plan.
    zooms = []
    footprint = cv2.dilate((count > 1).astype(np.uint8), np.ones((9, 9), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(footprint, connectivity=8)
    for label in sorted(range(1, n), key=lambda i: -int(stats[i, cv2.CC_STAT_AREA])):
        x, y, w, h, _ = stats[label]
        left, top = max(0, int(x) - 12), max(0, int(y) - 12)
        right, bottom = min(width, int(x + w) + 12), min(height, int(y + h) + 12)
        site = np.s_[top:bottom, left:right]
        contact = count[site] > 1
        involved = [i for i, chosen in selectors.items() if np.any(contact & chosen[site])]
        if len(involved) != 2:
            continue
        panels = [rgb[site]] + [
            np.where((owners[site] == i)[:, :, None], rgb[site], 255) for i in involved
        ]
        zooms.append(
            (
                {
                    "id": f"edge_{len(zooms) + 1}",
                    "source_bbox": [left, top, right, bottom],
                    "owners": [regions[i - 1]["id"] for i in involved],
                },
                panels,
            )
        )
        if len(zooms) == 8:
            break
    if zooms:
        contact_sheet = Image.new("RGB", (900, 170 * len(zooms)), "#e0e0e0")
        for row, (_, panels) in enumerate(zooms):
            for col, panel in enumerate(panels):
                scale = min(290 / panel.shape[1], 160 / panel.shape[0], 4)
                view = Image.fromarray(panel.astype(np.uint8)).resize(
                    (max(1, round(panel.shape[1] * scale)), max(1, round(panel.shape[0] * scale))),
                    Image.Resampling.NEAREST,
                )
                contact_sheet.paste(
                    view,
                    (col * 300 + (300 - view.width) // 2, row * 170 + (170 - view.height) // 2),
                )
        contact_sheet.save(directory / "contacts.png")
    return [meta for meta, _ in zooms]


def propose_masks(
    image: Path, regions: list[dict], directory: Path, output_size: tuple[int, int]
) -> tuple[list[dict], dict]:
    """Resolve small conflicts connected to actual, singly selected, matching colored ink.

    An unselected independent component (even a dot) or unresolved same-color
    intersection requires a new annotation. White interpolation margins are added
    only after every original strong-ink pixel has an independently anchored owner.
    """
    if any(r.get("pixel_mode", "all") != "all" or r.get("mask") for r in regions):
        raise ImageSceneError(
            "Embedded dark-glyph or external selectors need a revised explicit boundary."
        )
    with Image.open(image) as source:
        rgb = np.asarray(source.convert("RGB"))
    height, width = rgb.shape[:2]
    strong = rgb.min(axis=2) < BACKGROUND_THRESHOLD
    count = np.zeros((height, width), dtype=np.uint8)
    owners = np.zeros_like(count)
    text_area = np.zeros_like(strong)
    selectors = {}
    for kind in ("text", "graphic"):
        for index, region in enumerate(regions, 1):
            if region["kind"] != kind:
                continue
            selected = strong & _selector(region, width, height)
            if kind == "graphic":
                selected &= ~text_area
            else:
                text_area |= selected
            selectors[index] = selected
            count[selected] += 1
            owners[selected] = index
    owners[count != 1] = 0
    disputed = strong & (count != 1)
    missing = int((strong & (count == 0)).sum())
    overlapping = int((count > 1).sum())
    if disputed.sum() > min(45000, max(32, 0.12 * strong.sum())):
        raise ImageSceneError("Too much ink has uncertain ownership for boundary refinement.")
    if any(not np.any(owners == index) for index in selectors):
        raise ImageSceneError("Every region must have an unambiguous observed ink anchor.")
    radius = max(5, min(18, math.ceil(min(width, height) * 0.012)))
    _, components = cv2.connectedComponents(strong.astype(np.uint8), connectivity=8)
    slices = ndimage.find_objects(components)
    initial_seeds = owners.copy()
    faint_fringe = 0
    palettes = _stable_palettes(rgb, owners, selectors)
    palette_pixels = 0
    inconsequential_fringe = 0
    blended_contacts = 0
    seam_samples = 0
    for cid in np.unique(components[disputed]):
        box = slices[int(cid) - 1]
        component = components[box] == cid
        uncertain = disputed[box] & component
        query = np.column_stack(np.where(uncertain))
        seeds = owners[box]
        candidates = np.unique(seeds[component & ~uncertain])
        if not len(candidates) or len(query) > max(8, 0.25 * component.sum()):
            # Resampling/raster compression sometimes leaves a detached near-white
            # ringing edge immediately around a dark contour. Require BOTH tonal
            # evidence and one reviewed adjacent contour; an independent symbol,
            # colored speck, solid spot or ambiguous fringe remains an error.
            gy, gx = query[:, 0] + box[0].start, query[:, 1] + box[1].start
            sample = rgb[gy, gx].astype(np.int16)
            if (
                len(query) <= 150
                and sample.min() >= 235
                and (sample.max(1) - sample.min(1)).max() <= 18
                and not ndimage.binary_erosion(uncertain, iterations=2).any()
            ):
                neighborhood = max(4, round(min(width, height) * 0.007))
                around = (
                    slice(
                        max(0, int(gy.min()) - neighborhood),
                        min(height, int(gy.max()) + neighborhood + 1),
                    ),
                    slice(
                        max(0, int(gx.min()) - neighborhood),
                        min(width, int(gx.max()) + neighborhood + 1),
                    ),
                )
                core = (rgb[around].min(2) < 175) & (initial_seeds[around] > 0)
                nearby = np.unique(initial_seeds[around][core])
                if len(nearby) == 1:
                    distances = ndimage.distance_transform_edt(~core)
                    if distances[gy - around[0].start, gx - around[1].start].max() <= neighborhood:
                        owners[gy, gx] = nearby[0]
                        faint_fringe += len(query)
                        continue
            y, x = query[0]
            raise ImageSceneError(
                f"Ink near source ({x + box[1].start},{y + box[0].start}) lacks sufficient semantic seed evidence."
            )
        costs = np.full((len(query), len(candidates)), np.inf)
        core_distances = np.full_like(costs, np.inf)
        qy, qx = query.T
        colors = rgb[box].astype(np.int16)
        at_query = colors[qy, qx]
        for col, candidate in enumerate(candidates):
            points = np.column_stack(np.where(component & (seeds == candidate)))
            k = min(40, len(points))
            distances, neighbors = cKDTree(points).query(
                query, k=list(range(1, k + 1)), distance_upper_bound=radius
            )
            within = np.isfinite(distances)
            near = points[np.minimum(neighbors, len(points) - 1)]
            samples = colors[near[:, :, 0], near[:, :, 1]]
            difference = np.max(np.abs(samples - at_query[:, None, :]), axis=2)
            # An antialiased edge can be a mixture of nearby core color and the
            # white canvas. Require the observed RGB to lie on that color segment.
            ink = (255 - samples).astype(np.float32)
            observed = (255 - at_query[:, None, :]).astype(np.float32)
            fraction = (observed * ink).sum(2) / np.maximum(1, (ink * ink).sum(2))
            deviation = np.abs(observed - fraction[:, :, None] * ink).max(2)
            edge_score = np.where(
                (fraction >= 0.015) & (fraction <= 1) & (deviation <= 9), deviation + 5, np.inf
            )
            difference = np.minimum(difference, edge_score)
            score = np.where(within, difference, np.inf).min(axis=1)
            # Component identity can resolve a short fringe of one isolated object;
            # at an interface color support must independently discriminate its owner.
            if len(candidates) == 1:
                score[within.any(axis=1)] = 0
            admitted = (count[box][qy, qx] == 0) | selectors[int(candidate)][box][qy, qx]
            costs[:, col] = np.where(admitted, score, np.inf)
            core_distances[:, col] = np.where(
                within & (samples.min(2) < 207), distances, np.inf
            ).min(1)
        winners = np.argmin(costs, axis=1)
        best = costs[np.arange(len(query)), winners]
        accepted = best <= 42
        if len(candidates) > 1:
            second = np.partition(costs, 1, axis=1)[:, 1]
            accepted &= second >= best + 9
            # At nearly white fringes the absolute color margin shrinks. Accept
            # only when one distinct colored core is immediately adjacent and
            # every competing colored core is at least four pixels farther.
            closest = core_distances[np.arange(len(query)), winners]
            alternative = np.where(
                np.arange(len(candidates)) == winners[:, None], np.inf, core_distances
            ).min(1)
            accepted |= (
                (at_query.min(1) >= 235)
                & (best <= 9)
                & (closest <= 7)
                & (alternative >= closest + 4)
            )
            accepted |= (best <= 7) & (closest <= 1.42) & (alternative >= closest + 4)
            # Near a contact, a hand-measured seed polygon can include a few
            # edge colors from its neighbor. Estimate the stable palette from
            # the eroded interior of each observed region as additional evidence.
            palette_scores = np.full_like(costs, np.inf)
            for col, candidate in enumerate(candidates):
                palette = palettes.get(int(candidate))
                if palette is None or not len(palette):
                    continue
                paint = 255.0 - palette
                observed = 255.0 - at_query[:, None, :]
                fraction = np.clip(
                    (paint * observed).sum(2) / np.maximum(1, (paint * paint).sum(1)), 0, 1
                )
                deviation = np.abs(observed - fraction[:, :, None] * paint).max(2).min(1)
                palette_scores[:, col] = np.where(
                    (costs[:, col] <= 42) & (core_distances[:, col] <= radius), deviation, np.inf
                )
            winner = np.argmin(palette_scores, axis=1)
            score = palette_scores[np.arange(len(query)), winner]
            runner_up = np.partition(palette_scores, 1, axis=1)[:, 1]
            # Related colors on the antialias ramp have proportionally smaller
            # separations near white. Require actual RGB support for both tests.
            margin = np.maximum(1.8, 0.1 * (255 - at_query.min(1)))
            decided = ~accepted & (score <= 20) & (runner_up >= score + margin)
            winners[decided] = winner[decided]
            accepted |= decided
            palette_pixels += int(decided.sum())
            # Indistinguishable near-white fringes at an already located material
            # contact differ from the white board by at most 20 levels. Record
            # these explicitly and present the resulting masks for visual review.
            near_white = (
                ~accepted
                & (at_query.min(1) >= 235)
                & (best <= 5)
                & (second <= 13)
                & (np.min(core_distances, axis=1) <= 7)
            )
            if near_white.sum() <= max(10, min(100, round(0.0025 * component.sum()))):
                accepted |= near_white
                inconsequential_fringe += int(near_white.sum())
            # An antialias pixel where two painted materials touch can contain a
            # physical mixture of both colors (for example yellow over a black
            # outline). This is neither material's pure palette. Measure its
            # mixture against both anchored palettes within a few source pixels.
            for pixel in np.flatnonzero(~accepted):
                if at_query[pixel].min() >= 235:
                    order = np.argsort(core_distances[pixel])
                    first, next_one = order[:2]
                    if (
                        core_distances[pixel, first] <= 5
                        and core_distances[pixel, next_one] >= core_distances[pixel, first] + 3
                        and costs[pixel, first] <= 10
                    ):
                        winners[pixel] = first
                        accepted[pixel] = True
                        inconsequential_fringe += 1
                        continue
                possible = np.flatnonzero(np.isfinite(costs[pixel]) & (core_distances[pixel] <= 7))
                if len(possible) != 2:
                    continue
                left, right = possible
                a, b = (palettes.get(int(candidates[col])) for col in (left, right))
                if a is None or b is None:
                    continue
                side = _mixed_material_owner(at_query[pixel], a, b)
                if side is not None:
                    winners[pixel] = possible[side]
                    accepted[pixel] = True
                    blended_contacts += 1
            residual_rows = np.flatnonzero(~accepted)
            if len(residual_rows) <= max(4, min(16, round(0.0004 * component.sum()))):
                # Two adjacent neutral materials can have nearly identical
                # antialias shades. Admit individual boundary samples only when
                # both already identified foreground materials have independent
                # source evidence right there. Never extend to a third object.
                for pixel in residual_rows:
                    plausible = np.flatnonzero((costs[pixel] <= 12) & (core_distances[pixel] <= 5))
                    if (
                        len(plausible) == 2
                        and np.ptp(at_query[pixel]) <= 15
                        and min(at_query[pixel]) >= 160
                    ):
                        choose = plausible[np.argmin(costs[pixel, plausible])]
                        winners[pixel] = choose
                        accepted[pixel] = True
                        seam_samples += 1
        if not accepted.all():
            first = np.flatnonzero(~accepted)[0]
            y, x = query[first]
            observed = {
                regions[int(i) - 1]["id"]: round(float(score), 1)
                for i, score in zip(candidates, costs[first], strict=False)
                if np.isfinite(score)
            }
            raise ImageSceneError(
                f"{int((~accepted).sum())} boundary pixels lack distinct connected color evidence "
                f"near source ({x + box[1].start},{y + box[0].start}) RGB {colors[y, x].tolist()}, "
                f"candidate color errors {observed}; revise the named selectors."
            )
        seeds[qy, qx] = candidates[winners]
    if np.any(strong & (owners == 0)):
        raise ImageSceneError("Source boundary refinement left unowned ink.")
    # Lanczos scaling and the renderer's antialias rule can expose neutral pixels
    # adjoining a verified core. Extend only through that narrow blank perimeter.
    dilation = math.ceil(6 * max(1, width / output_size[0], height / output_size[1]))
    distances, nearest = ndimage.distance_transform_edt(~strong, return_indices=True)
    fringe = ~strong & (distances <= dilation)
    owners[fringe] = owners[nearest[0][fringe], nearest[1][fringe]]
    directory.mkdir(parents=True, exist_ok=True)
    proposed = []
    for index, region in enumerate(regions, 1):
        mask = directory / (region["id"] + ".png")
        Image.fromarray((owners == index).astype(np.uint8) * 255).save(mask)
        proposed.append(
            {
                **{key: region[key] for key in ("id", "kind", "description", "pixel_mode")},
                "mask": str(mask.resolve()),
            }
        )
    interfaces = _interface_sheet(rgb, count, owners, selectors, regions, directory)
    return proposed, {
        "source_size": [width, height],
        "overlap_pixels": overlapping,
        "unselected_pixels": missing,
        "neutral_ringing_pixels": faint_fringe,
        "stable_palette_pixels": palette_pixels,
        "reviewed_contact_fringe_pixels": inconsequential_fringe,
        "two_material_blend_pixels": blended_contacts,
        **({"similar_neutral_contact_pixels": seam_samples} if seam_samples else {}),
        "maximum_ink_distance_px": radius,
        "minimum_competitor_rgb_margin": 9,
        "maximum_matching_rgb_distance": 42,
        "blank_interpolation_margin_px": dilation,
        "algorithm": "connected actual-ink seeds and observed local color evidence",
        "enlarged_interfaces": interfaces,
        "requires_independent_visual_review": True,
    }
