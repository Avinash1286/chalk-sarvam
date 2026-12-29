"""Last local attempt on a usable board after its creative budget is spent.

Keep the usual renderer's coverage, disjointness and final RGB checks. The
uncertainty here is *which cue* owns an actual mark, never what to paint.
"""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image
from scipy import ndimage
from scipy.optimize import linear_sum_assignment

from ..storyboard.core import PlanError
from ..storyboard.projection import lettering_hosts
from . import pixel_cache
from .annotation import (
    FragmentedTexture,
    heading_correction,
    inspect_ownership,
    measure_heading,
    measured_selectors,
)
from .component_recovery import recover_components
from .image_scene import ImageSceneError, ImageSceneRenderer, darkest_channel
from .local_inspect import CORE_INK_THRESHOLD, _detect_text_lines_cv, map_scene_locally
from .text_triage import caption_landmarks, joined_caption_rows


def _keep_intact_art(owners, labels, stats, regions, graphics, missing):
    """Protect a continuous silhouette against a crossing or oversized selector.

    A small measured needle or arrow can be completely inside a broad selector.
    Prefer a close fit to its whole outline. Never merge separate touching parts
    on a vote alone or take ownership away from measured lettering.
    """
    if len(graphics) < 2 or len(stats) > 2500:
        return
    height, width = labels.shape
    x, y, w, h, area = stats.T.astype(np.float64)
    size = w * h
    counts = np.bincount(
        (labels * (len(regions) + 1) + owners).ravel(),
        minlength=len(stats) * (len(regions) + 1),
    ).reshape(len(stats), -1)
    ink = counts[:, graphics]
    eligible = (area >= 16) & (ink.sum(axis=1) == area) & ((ink > 0).sum(axis=1) > 1)
    eligible[0] = False
    if not eligible.any():
        return
    affinity = np.zeros_like(ink, dtype=np.float64)
    for col, owner in enumerate(graphics):
        region = regions[owner - 1]
        if region["id"] in missing:
            continue
        for box in region.get("boxes", []):
            left = box["x"] * width / 1000
            top = box["y"] * height / 1000
            bw = box["width"] * width / 1000
            bh = box["height"] * height / 1000
            dx = np.minimum(x + w, left + bw) - np.maximum(x, left)
            dy = np.minimum(y + h, top + bh) - np.maximum(y, top)
            overlap = dx.clip(min=0) * dy.clip(min=0)
            # A real marker on a path is connected ink too. When a small
            # nested selector is substantially filled, leave the component
            # intact for the independent color and shape test in joined_tip.
            nested = (
                (overlap >= 0.95 * bw * bh)
                & (bw * bh < 0.2 * size)
                & (ink[:, col] >= 0.25 * bw * bh)
            )
            eligible &= ~nested
            fit = overlap / np.maximum(1, size + bw * bh - overlap)
            # A group of small dots may share one box. Only use a shifted
            # box if it covers a meaningful part and is far more specific.
            matching_size = (
                (abs(w - bw) <= 0.12 * w)
                & (abs(h - bh) <= 0.12 * h)
                & ((abs(x - left) <= w * 0.1) | (abs(y - top) <= h * 0.1))
            )
            fit[(ink[:, col] == 0) | ((overlap < 0.28 * size) & ~matching_size)] = 0
            affinity[:, col] = np.maximum(affinity[:, col], fit)
    choice = affinity.argmax(axis=1)
    best = affinity.max(axis=1)
    runner_up = np.partition(affinity, -2, axis=1)[:, -2]
    compact = (w <= width * 0.13) & (h <= height * 0.2)
    resolved = (
        eligible
        & (best >= runner_up * 2)
        & ((best >= 0.70) | (compact & (best >= 0.045) & (best >= 5 * runner_up)))
    )
    if resolved.any():
        winner = np.zeros(len(stats), dtype=owners.dtype)
        winner[resolved] = np.array(graphics)[choice[resolved]]
        fixed = winner[labels]
        np.copyto(owners, fixed, where=fixed != 0)


def _keep_inscriptions(owners, rgb, components, stats, regions, design):
    """A highlight joins its lettering into one color component.

    Recover only dark ink enclosed by a colored fill that already has some
    measured lettering. The outside border and all other cues keep their pixels.
    """
    hosts = lettering_hosts(design["graphics"], design["texts"])
    if not hosts:
        return
    index = {r["id"]: i for i, r in enumerate(regions, 1)}
    for label, shape in hosts.items():
        text, graphic = index.get(label), index.get(shape)
        if not text or not graphic:
            continue
        for cid in np.unique(components[owners == text]):
            if not cid:
                continue
            x, y, w, h, area = stats[cid]
            if area < 16:
                continue
            roi = np.s_[y : y + h, x : x + w]
            local = owners[roi]
            patch = components[roi] == cid
            if not np.any((local == graphic) & patch):
                continue
            color = rgb[roi]
            peak = color.max(axis=2)
            # Near-black glyphs are holes in the fill. The outside edge
            # and any attached leader line remain connected to the exterior.
            chroma = peak - darkest_channel(color)
            fill = patch & (chroma >= 45) & (peak >= 190)
            if not fill.any():
                continue
            holes = ndimage.binary_fill_holes(fill) & patch & ~fill
            black = (peak < 145) & (chroma < 52)
            if not (holes & black & (local == text)).any():
                continue
            # All glyphs in one inscription, including dots and additional
            # rows missed by a narrow selector, share one instant text cue.
            glyphs = holes & (peak < 190)
            # Include the antialias fringe when scaling the original to HD.
            fringe = ndimage.binary_dilation(glyphs) & fill
            local[(glyphs | fringe) & (local == graphic)] = text


def _partition(image, regions, missing, design, work):
    """Resolve ambiguous boundaries once, at original resolution, without splitting glyphs."""
    rgb, content = pixel_cache.board(image).rgb_content()
    height, width = content.shape
    core = darkest_channel(rgb) < CORE_INK_THRESHOLD
    if not core.any():
        core = content
    if not core.any():
        raise PlanError("Cannot animate an empty source")
    n, labels, stats, centroids = pixel_cache.components(core)
    canvas = SimpleNamespace(width=width, height=height, source=rgb, content=content)
    embedded = {t["id"] for t in design["texts"] if t.get("embedded_in")}
    owners = np.zeros_like(labels, dtype=np.uint16)
    targets, masks = {}, []
    for i, region in enumerate(regions, 1):
        text = region["kind"] == "text"
        mask = ImageSceneRenderer._selector(canvas, region) & core
        if text:
            # A loose caption can surround its entire illustration. Keep
            # the drawing on its own cue when neutral lettering is present.
            dark = ImageSceneRenderer._selector(canvas, dict(region, pixel_mode="dark")) & core
            if region["id"] in embedded or dark.any():
                mask = dark
        # A measured selector takes precedence over an estimated design box.
        # Small nested regions own their own ink. Embedded lettering uses
        # exactly the renderer's dark neutral core and antialias fringe.
        masks.append((text, region["id"] not in missing, -int(mask.sum()), i, mask))
        box = (region.get("boxes") or [None])[0]
        if box:
            targets[i] = (
                (box["x"] + box["width"] / 2) * width / 1000,
                (box["y"] + box["height"] / 2) * height / 1000,
            )
        else:
            points = np.array(region["polygons"][0])
            targets[i] = points.mean(axis=0) * (width / 1000, height / 1000)
    for _, _, _, i, mask in sorted(masks):
        owners[mask] = i
    texts = [i for i, r in enumerate(regions, 1) if r["kind"] == "text"]
    graphics = [i for i, r in enumerate(regions, 1) if r["kind"] == "graphic"]
    # Group complete neutral letter rows on one instant cue, even for clipped
    # captions. Avoid quadratic line clustering on a severely textured page.
    if texts and n <= 2500:
        lines = _detect_text_lines_cv(rgb, labels, stats, n)
        disputed = []
        # Some diagrams include a scale reading inside the drawing. A
        # clipped selector can detach a unit and animate it on the next
        # object. Only an unambiguous existing label on this beat can host
        # those pixels. No additional drawing or cue is introduced.
        readouts = {}
        same_beat = {}
        for text in design["texts"]:
            if not text.get("embedded_in") and text["id"] != "board_title":
                same_beat.setdefault(text.get("beat_id"), []).append(text["id"])
        graphic_beat = {g["id"]: g.get("beat_id") for g in design["graphics"]}
        for line in lines:
            x, y, right, bottom = line["px"]
            view = np.s_[y:bottom, x:right]
            glyphs = np.isin(labels[view], line["cids"])
            votes = np.bincount(owners[view][glyphs], minlength=len(regions) + 1)
            if not votes[texts].any() or np.count_nonzero(votes[texts]) > 1:
                disputed.append(line)
            if not votes[texts].any() and votes[0] and line["count"] >= 2:
                candidates = [i for i in graphics if votes[i]]
                if len(candidates) == 1 and votes[candidates[0]] >= votes.sum() * 0.25:
                    beat = graphic_beat.get(regions[candidates[0] - 1]["id"])
                    if beat and len(same_beat.get(beat, [])) == 1:
                        readouts[tuple(line["px"])] = same_beat[beat][0]
            if votes[texts].any():
                owner = max(texts, key=votes.__getitem__)
            elif line["count"] >= 2 and not votes[graphics].any():
                center = np.array([(x + right) / 2, (y + bottom) / 2])
                owner = min(texts, key=lambda i: np.linalg.norm(targets[i] - center))
            else:
                continue
            owners[view][glyphs] = owner
        by_id = {regions[i - 1]["id"]: i for i in texts}
        for cid, caption in joined_caption_rows(
            rgb, lines, stats, design["texts"], disputed=disputed, readouts=readouts
        ).items():
            if caption in by_id:
                x, y, w, h = stats[cid, :4]
                view = np.s_[y : y + h, x : x + w]
                owners[view][labels[view] == cid] = by_id[caption]

    # Complete clipped contours. A fully orphaned mark follows the nearest
    # graphic cue as a whole, never a pixel-by-pixel split among neighbors.
    unknown = core & (owners == 0)
    if unknown.any():
        winner = np.zeros(n, dtype=owners.dtype)
        best = np.zeros(n, dtype=np.int64)
        for i in targets:
            votes = np.bincount(labels[owners == i], minlength=n)
            better = votes > best
            winner[better] = i
            best[better] = votes[better]
        orphaned = np.flatnonzero(best[1:] == 0) + 1
        # Coincident selectors sometimes claim the same object even though
        # the page has several disconnected drawings. Pair visible islands
        # with unused cues before attaching smaller residual marks.
        unused = sorted(set(graphics) - set(np.unique(owners)))
        islands = orphaned[stats[orphaned, 4] >= 16]
        if unused and islands.size:
            anchors = np.array([targets[i] for i in unused])
            costs = np.linalg.norm(anchors[:, None] - centroids[islands], axis=2)
            rows, cols = linear_sum_assignment(costs)
            winner[islands[cols]] = np.array(unused)[rows]
            orphaned = orphaned[winner[orphaned] == 0]
        distance = np.full(len(orphaned), np.inf)
        for i in graphics or texts:
            d = np.linalg.norm(centroids[orphaned] - targets[i], axis=1)
            closer = d < distance
            winner[orphaned[closer]] = i
            distance[closer] = d[closer]
        owners[unknown] = winner[labels[unknown]]

    _keep_intact_art(owners, labels, stats, regions, graphics, missing)
    if texts and graphics:
        _keep_inscriptions(owners, rgb, labels, stats, regions, design)
    # Carry native ownership through all antialias fringes and Lanczos ringing.
    # Only the renderer's source-content predicate determines visible pixels.
    nearest = ndimage.distance_transform_edt(
        owners == 0, return_distances=False, return_indices=True
    )
    owners = owners[nearest[0], nearest[1]]
    output = []
    for i, region in enumerate(regions, 1):
        mask = owners == i
        if not mask.any():
            continue  # No painted counterpart. Do not invent a mark or cue.
        path = work / f"exhausted-{i}.png"
        Image.fromarray(mask.astype(np.uint8) * 255).save(path, compress_level=1)
        output.append(
            dict(
                id=region["id"],
                kind=region["kind"],
                description=region["description"],
                pixel_mode="all",
                mask=str(path.resolve()),
            )
        )
    return output


def finish_mapping(image: Path, annotation, scene, design, work: Path, size, reason):
    """Prefer exact selectors. Reassign source pixels only if the geometry is unusable."""
    regions, missing = measured_selectors(annotation or {"regions": []}, design)
    expected = {item["id"] for item in design["texts"] + design["graphics"]}
    if any(item["id"] in missing for item in design["texts"]):
        # The artist's intended layout can differ considerably from the
        # actual lettering. Use uniquely identified local readings only.
        hints = caption_landmarks(image, design, include_wrapped=True).get("measured_lines", [])
        texts = []
        for text in design["texts"]:
            matches = [h["bounds"] for h in hints if h["candidate"] == text["id"]]
            if text["id"] in missing and len(matches) == 1:
                x, y, width, height = matches[0]
                text = dict(text, bounds=dict(x=x, y=y, width=width, height=height))
            texts.append(text)
        design = dict(design, texts=texts)
    for kind in ("texts", "graphics"):
        for item in design[kind]:
            if item["id"] in missing:
                regions.append(
                    dict(
                        id=item["id"],
                        kind=kind[:-1],
                        boxes=[item["bounds"]],
                        pixel_mode="all",
                        description=item.get("description") or item["id"],
                    )
                )
    if not regions:
        raise PlanError("No design cues for the source")

    def proposals():
        if not missing:
            yield "selector", regions
        measured = recover_components(image, regions, design, work)
        if measured:
            yield "components", measured
        if len(missing) == len(expected):
            # No usable measurements survived the selector. Try the normal
            # local mapper's complete component assignment before relying
            # on approximate boxes. A texture warning is nonfatal here.
            try:
                local = map_scene_locally(
                    image, scene, design, work, "exhausted", size, extend_unresolved_paper=True
                )
            except FragmentedTexture:
                local = None
            if local and local.passed and local.regions:
                yield "local", local.regions
        yield "partition", _partition(image, regions, missing, design, work)

    for method, proposed in proposals():
        try:
            renderer, checks = inspect_ownership(image, proposed, work, size, allow_fragmented=True)
            break
        except ImageSceneError:
            if method == "partition":
                raise
    warnings = [str(reason), *(annotation or {}).get("artwork_issues", [])]
    omitted = sorted(expected - {r["id"] for r in proposed})
    if omitted:
        warnings.append("No independently owned source ink for " + ", ".join(omitted))
    if any(count > 1200 for count in checks["component_counts"].values()):
        warnings.append("Source contains fragmented texture")
    title = next((t["id"] for t in design["texts"] if t.get("relative_size") == "title"), None)
    if title in renderer.masks:
        try:
            placement = measure_heading(renderer, design, scene["heading_layout"])
        except PlanError as exc:
            warnings.append(str(exc))
        else:
            checks["heading_placement"] = placement
            if not placement["passed"]:
                warnings.append(heading_correction(placement))
    metrics = dict(geometry=method, unmeasured_ids=missing, omitted_ids=omitted)
    return proposed, checks, warnings, metrics
