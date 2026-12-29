from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from . import pixel_cache
from .annotation import heading_correction, inspect_ownership, measure_heading
from .checks import _json
from .image_scene import BACKGROUND_THRESHOLD, ImageSceneError, _sha, _staged, darkest_channel
from .mask_repair import propose_masks
from .scene_recovery import ownership_failure, recover_scene_geometry, reported_embedding_conflict


def _unchanged_inspection(verified, image, regions, work, output_size):
    """Reuse only the successful in-process renderer check for these exact inputs."""
    renderer, checks = verified
    if (
        renderer.base != work.resolve()
        or renderer.source_path != image.resolve()
        or (renderer.width, renderer.height) != tuple(output_size)
        or renderer.regions != regions
        or not checks.get("all_source_ink_owned")
        or checks.get("overlapping_ink") is not False
        or not checks.get("final_source_identity")
        or _sha(renderer.source_path) != renderer.source_sha
    ):
        return False
    paths = {_staged(renderer.base, region["mask"]) for region in regions if region.get("mask")}
    return {
        path.relative_to(renderer.base).as_posix(): _sha(path) for path in paths
    } == renderer._mask_files


def _inspect_pixels(
    image, regions, scene, design, work, tag, output_size, *, annotation=None, verified=None
):
    """Keep the large renderer, masks and diagnostic canvases inside one local-work slot."""
    repair = None
    new_recovery = annotation is not None
    try:
        if verified is not None and _unchanged_inspection(
            verified, image, regions, work, output_size
        ):
            renderer, checks = verified
            checks = checks.copy()
        else:
            renderer, checks = inspect_ownership(image, regions, work, output_size)
    except ImageSceneError as initial_error:
        try:
            if new_recovery and ownership_failure(initial_error):
                regions, repair, renderer, checks = recover_scene_geometry(
                    image, regions, design, annotation, work, tag, output_size
                )
            else:
                regions, repair = propose_masks(image, regions, work / f"{tag}-masks", output_size)
                renderer, checks = inspect_ownership(image, regions, work, output_size)
        except ImageSceneError as repair_error:
            raise ImageSceneError(
                f"{initial_error} Source repair: {repair_error}"
            ) from repair_error
    else:
        if new_recovery and reported_embedding_conflict(annotation):
            try:
                regions, repair, renderer, checks = recover_scene_geometry(
                    image,
                    regions,
                    design,
                    annotation,
                    work,
                    tag,
                    output_size,
                    boundaries_failed=False,
                )
            except ImageSceneError as glyph_error:
                raise ImageSceneError(
                    f"Unresolved embedded glyph selector: {glyph_error}"
                ) from glyph_error
    if repair:
        checks["boundary_proposal"] = repair
        _json(work / f"{tag}-mask-repair.json", repair)
    if alignment := scene.get("heading_layout"):
        checks["heading_placement"] = measure_heading(renderer, design, alignment)
    _json(work / f"{tag}-ownership.json", checks)
    placement = checks.get("heading_placement")
    heading_error = heading_correction(placement) if placement and not placement["passed"] else None
    return regions, repair, heading_error


def _snap_tiny_unowned_ink(
    image: Path, regions: list[dict], work: Path, tag: str, output_size: tuple[int, int]
) -> list[dict] | None:
    """Deterministically resolve tiny unowned core ink (<1.5%), faint compression haze, and tiny graphic overlaps (<2%)."""
    from scipy import ndimage

    from .local_inspect import CORE_INK_THRESHOLD

    source = pixel_cache.board(image)
    src, content = source.rgb_content()
    height, width = src.shape[:2]
    total_ink = int(content.sum())
    if total_ink == 0:
        return None
    core = darkest_channel(src) < CORE_INK_THRESHOLD
    if not core.any():
        core = darkest_channel(src) < BACKGROUND_THRESHOLD
    core_total = int(core.sum())

    ordered = [r for r in regions if r["kind"] == "text"] + [
        r for r in regions if r["kind"] == "graphic"
    ]
    id_to_idx = {r["id"]: i for i, r in enumerate(ordered, 1)}

    def _rasterize(reg: dict) -> np.ndarray:
        sel = np.zeros((height, width), dtype=np.uint8)
        for box in ([reg["box"]] if "box" in reg else []) + list(reg.get("boxes", [])):
            x0, y0 = max(0, round(box["x"] * width / 1000)), max(0, round(box["y"] * height / 1000))
            x1, y1 = (
                min(width, round((box["x"] + box["width"]) * width / 1000)),
                min(height, round((box["y"] + box["height"]) * height / 1000)),
            )
            sel[y0:y1, x0:x1] = 1
        for poly in ([reg["polygon"]] if "polygon" in reg else []) + list(reg.get("polygons", [])):
            pairs = (
                list(zip(poly[0::2], poly[1::2], strict=False))
                if poly and isinstance(poly[0], (int, float))
                else poly
            )
            pts = np.array(
                [
                    [
                        min(round(x * width / 1000), width - 1),
                        min(round(y * height / 1000), height - 1),
                    ]
                    for x, y in pairs
                ],
                dtype=np.int32,
            )
            if len(pts) >= 3:
                cv2.fillPoly(sel, [pts], 1)
        if reg.get("mask"):
            ext = pixel_cache.mask(reg["mask"], (width, height)) >= 128
            mask = (
                (sel.astype(bool) & ext)
                if (reg.get("boxes") or reg.get("polygons") or "box" in reg or "polygon" in reg)
                else ext
            )
        else:
            mask = sel.astype(bool)
        return mask & content

    owners = np.zeros((height, width), dtype=np.uint16)
    # 1. Assign texts first (texts always take priority over graphics; text/text overlap fails safely).
    for reg in ordered:
        if reg["kind"] != "text":
            continue
        mask = _rasterize(reg)
        if not mask.any() or np.any(owners[mask] != 0):
            return None
        owners[mask] = id_to_idx[reg["id"]]

    # 2. Rasterize graphics on remaining non-text ink and resolve tiny graphic/graphic overlaps cleanly.
    graphic_masks: list[tuple[int, np.ndarray]] = []
    claim_count = np.zeros((height, width), dtype=np.uint16)
    for reg in ordered:
        if reg["kind"] != "graphic":
            continue
        mask = _rasterize(reg) & (owners == 0)
        if not mask.any():
            return None
        graphic_masks.append((id_to_idx[reg["id"]], mask))
        claim_count[mask] += 1

    overlap = claim_count > 1
    overlap_count = int(overlap.sum())
    if overlap_count > max(1500, round(total_ink * 0.02)):
        return None

    graphic_core = np.zeros((height, width), dtype=np.uint16)
    for idx, mask in graphic_masks:
        exclusive = mask & ~overlap
        if not exclusive.any():
            return None
        graphic_core[exclusive] = idx
    if overlap_count > 0:
        _, nearest_g = ndimage.distance_transform_edt(graphic_core == 0, return_indices=True)
        graphic_core[overlap] = graphic_core[nearest_g[0][overlap], nearest_g[1][overlap]]
    owners[graphic_core > 0] = graphic_core[graphic_core > 0]

    # 3. Absorb artist-added decorative pill/box backings that strictly enclose a single annotated
    #    text label (e.g. a colored pill painted behind a label with embedded_in=''), then snap tiny
    #    unowned core ink + faint (235..249) background compression haze at native resolution.
    uncovered = content & (owners == 0)
    uncovered_count = int(uncovered.sum())
    uncovered_core_count = int((core & (owners == 0)).sum())
    core_limit = max(600, round(core_total * 0.015))
    if uncovered_core_count > core_limit:
        n_unc, unc_labels, unc_stats, _ = pixel_cache.components(uncovered)
        region_bboxes: dict[int, tuple[int, int, int, int]] = {}
        region_kinds: dict[int, str] = {}
        for reg in ordered:
            ridx = id_to_idx[reg["id"]]
            region_kinds[ridx] = reg["kind"]
            ys_r, xs_r = np.where(owners == ridx)
            if len(ys_r):
                region_bboxes[ridx] = (
                    int(xs_r.min()),
                    int(ys_r.min()),
                    int(xs_r.max()) + 1,
                    int(ys_r.max()) + 1,
                )
        max_pill_core = round(core_total * 0.15)
        for ucid in range(1, n_unc):
            ux, uy, uw, uh, _ = (int(v) for v in unc_stats[ucid])
            cmask = unc_labels == ucid
            c_core = int((cmask & core).sum())
            if c_core == 0 or c_core > max_pill_core:
                continue
            ux2, uy2 = ux + uw, uy + uh
            enclosed_texts: list[int] = []
            conflict_other = False
            for ridx, (rx1, ry1, rx2, ry2) in region_bboxes.items():
                iw = max(0, min(ux2, rx2) - max(ux, rx1))
                ih = max(0, min(uy2, ry2) - max(uy, ry1))
                inter = iw * ih
                rarea = max(1, (rx2 - rx1) * (ry2 - ry1))
                frac = inter / rarea
                if region_kinds[ridx] == "text" and frac >= 0.80:
                    enclosed_texts.append(ridx)
                elif frac > 0.05:
                    conflict_other = True
                    break
            if not conflict_other and len(enclosed_texts) == 1:
                tidx = enclosed_texts[0]
                tmask_dil = ndimage.binary_dilation(owners == tidx, iterations=12)
                if np.any(cmask & tmask_dil):
                    owners[cmask] = tidx
        uncovered = content & (owners == 0)
        uncovered_count = int(uncovered.sum())
        uncovered_core_count = int((core & (owners == 0)).sum())
    if uncovered_core_count > core_limit:
        return None
    if uncovered_count > 0:
        _, nearest = ndimage.distance_transform_edt(owners == 0, return_indices=True)
        owners[uncovered] = owners[nearest[0][uncovered], nearest[1][uncovered]]

    # Extend narrow blank perimeter for Lanczos antialiasing fringes.
    dilation = max(4, round(8 * max(1.0, width / output_size[0], height / output_size[1])))
    dist_blank, nearest_all = ndimage.distance_transform_edt(owners == 0, return_indices=True)
    fringe = (owners == 0) & (dist_blank <= dilation)
    owners[fringe] = owners[nearest_all[0][fringe], nearest_all[1][fringe]]

    # 4. Also snap tiny Lanczos-overshoot unowned ink measured at output_size.
    resized, out_content = source.rgb_content(output_size)
    out_core = darkest_channel(resized) < CORE_INK_THRESHOLD
    if not out_core.any():
        out_core = darkest_channel(resized) < BACKGROUND_THRESHOLD
    out_covered = (
        np.asarray(
            Image.fromarray((owners > 0).astype(np.uint8) * 255).resize(
                output_size, Image.Resampling.NEAREST
            )
        )
        > 127
    )
    out_unowned = out_content & ~out_covered
    out_unowned_count = int(out_unowned.sum())
    out_unowned_core_count = int((out_core & ~out_covered).sum())
    if out_unowned_core_count > max(600, round(int(out_core.sum()) * 0.015)):
        return None
    if out_unowned_count > 0:
        unowned_dil = ndimage.binary_dilation(out_unowned, iterations=2)
        unowned_src = (
            np.asarray(
                Image.fromarray(unowned_dil.astype(np.uint8) * 255).resize(
                    (width, height), Image.Resampling.BILINEAR
                )
            )
            > 0
        )
        patch = (owners == 0) & unowned_src
        owners[patch] = owners[nearest_all[0][patch], nearest_all[1][patch]]
    elif uncovered_count == 0 and overlap_count == 0 and all(r.get("mask") for r in regions):
        return None

    mask_dir = work / f"{tag}-snapped-masks"
    mask_dir.mkdir(parents=True, exist_ok=True)
    snapped = []
    for reg in regions:
        idx = id_to_idx[reg["id"]]
        mask_path = mask_dir / f"{reg['id']}.png"
        Image.fromarray((owners == idx).astype(np.uint8) * 255).save(mask_path, compress_level=1)
        snapped.append(
            {
                "id": reg["id"],
                "kind": reg["kind"],
                "description": reg.get("description", reg["id"]),
                "pixel_mode": "all",
                "mask": str(mask_path.resolve()),
            }
        )
    return snapped
