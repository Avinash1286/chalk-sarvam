"""Recover instant text from measured, high-contrast lettering on a flat face."""

from collections import defaultdict
from hashlib import sha256
from io import BytesIO

import cv2
import numpy as np
from PIL import Image
from scipy import ndimage

from .atomic_file import write_atomic
from .image_scene import ImageSceneError
from .mask_repair import _selector


def _fail(rid, message):
    raise ImageSceneError(f"{rid}: cannot establish embedded glyph ownership. {message}")


def _store_mask(directory, pixels):
    output = BytesIO()
    Image.fromarray(pixels.astype(np.uint8) * 255).save(output, format="PNG", compress_level=1)
    data = output.getvalue()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (sha256(data).hexdigest() + ".png")
    if not path.is_file() or path.read_bytes() != data:
        write_atomic(path, data)
    return str(path.resolve())


def _patch(rgb, box, pad, rid):
    h, w = rgb.shape[:2]
    left, top = round(w * box["x"] / 1000), round(h * box["y"] / 1000)
    right = round(w * (box["x"] + box["width"]) / 1000)
    bottom = round(h * (box["y"] + box["height"]) / 1000)
    x, y = left - pad, top - pad
    if min(right - left, bottom - top) < 3 or x < 0 or y < 0 or right + pad > w or bottom + pad > h:
        _fail(rid, "The measured glyph lacks a surrounding sample of the face.")
    return rgb[y : bottom + pad, x : right + pad], x, y


def _ring(values, n):
    return np.concatenate(
        (
            values[:n].reshape(-1, 3),
            values[-n:].reshape(-1, 3),
            values[n:-n, :n].reshape(-1, 3),
            values[n:-n, -n:].reshape(-1, 3),
        )
    )


def _measure_glyph(tile, pad, rid, literal):
    surrounding = _ring(tile, pad)
    fill = np.median(surrounding, axis=0)
    deviation = np.abs(surrounding - fill).max(axis=1)
    if deviation.max() > 55 or np.percentile(deviation, 98) > 26:
        _fail(rid, "The selector touches another stroke or a nonuniform surface.")
    gray = cv2.cvtColor(tile, cv2.COLOR_RGB2GRAY).astype(np.float32)
    fill_light = float(np.dot(fill, [0.299, 0.587, 0.114]))
    ink_light = float(np.percentile(gray[pad:-pad, pad:-pad], 10))
    if fill_light < 140 or fill_light - ink_light < 75:
        _fail(rid, "The foreground and the face lack two distinct lightness levels.")
    midpoint = (fill_light + ink_light) / 2
    core = gray < midpoint
    core_count, _ = cv2.connectedComponents(core.astype(np.uint8), connectivity=8)
    if core_count <= 1 or core_count - 1 > 4 * max(1, len(literal)):
        _fail(rid, "The measured letter cores are missing or fragmented.")
    # Keep the antialiased transition joined to a verified stroke. The rim
    # sample supplies the noise floor for this particular generated paint.
    ring_gray = surrounding @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    noise = max(5.0, float(np.percentile(np.abs(ring_gray - fill_light), 99)) + 3)
    mask = ndimage.binary_propagation(
        core, structure=np.ones((3, 3), bool), mask=gray < fill_light - noise
    )
    if mask[[0, -1]].any() or mask[:, [0, -1]].any() or mask.mean() > 0.72 or core.mean() < 0.02:
        _fail(
            rid,
            "The lettering reaches the edge of the sample or does not isolate a distinct shape.",
        )
    return mask, int(np.count_nonzero(core)), midpoint, fill, int(np.ceil(fill_light - noise)) - 1


def _enclosed_face(rgb, x, y, glyph, midpoint, fill, host, rid):
    h, w = rgb.shape[:2]
    gh, gw = glyph.shape
    # Work locally. A closed face must fit entirely inside the search window.
    x0, y0 = max(0, x - 2 * gw), max(0, y - 2 * gh)
    x1, y1 = min(w, x + 3 * gw), min(h, y + 3 * gh)
    patch = rgb[y0:y1, x0:x1]
    light = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY) > midpoint
    _, labels, stats, _ = cv2.connectedComponentsWithStats(light.astype(np.uint8), connectivity=8)
    interior_id = labels[y - y0, x - x0]
    if not interior_id:
        _fail(rid, "The sample does not start inside an intact light face.")
    lx, ly, lw, lh, _ = stats[interior_id]
    if lx == 0 or ly == 0 or lx + lw >= light.shape[1] or ly + lh >= light.shape[0]:
        _fail(rid, "The earlier graphic has no closed contrasting rim around the later label.")
    enclosed = ndimage.binary_fill_holes(labels == interior_id)
    glyph_in_patch = np.zeros_like(enclosed)
    glyph_in_patch[y - y0 : y - y0 + gh, x - x0 : x - x0 + gw] = glyph
    if np.any(glyph_in_patch & ~enclosed) or np.any(enclosed & ~host[y0:y1, x0:x1]):
        _fail(rid, "The closed face does not enclose exactly this glyph within its host.")
    if np.any(enclosed & ~light & ~glyph_in_patch):
        _fail(rid, "Other dark details on the same face would change their narration cue.")
    # The face must contain a single material. The bounded rim transition
    # can include mixtures of outline and fill, so sample its interior.
    interior = cv2.erode(
        (enclosed & ~glyph_in_patch).astype(np.uint8), np.ones((5, 5), np.uint8)
    ).astype(bool)
    samples = patch[interior]
    if not len(samples) or np.percentile(np.abs(samples - fill).max(axis=1), 99) > 32:
        _fail(rid, "The delayed face contains more than one identifiable material.")
    full = np.zeros((h, w), dtype=bool)
    full[y0:y1, x0:x1] = enclosed
    return full


def recover_glyphs(image, regions, design, directory, *, annotation):
    """Return corrected text/face ownership and the associations for derived graphic cues.

    Used on the repair path after outer selectors have been recovered. Source
    images and reviewed words are immutable. Existing explicit masks are final.
    """
    annotated = {entry["id"]: entry for entry in annotation["regions"]}
    planned = {entry["id"]: entry for entry in design["texts"]}
    candidates = [
        r
        for r in regions
        if r["kind"] == "text"
        and not r.get("mask")
        and (annotated[r["id"]]["pixel_mode"] == "dark" or planned[r["id"]].get("embedded_in"))
    ]
    report = {"glyphs": [], "deferred_graphics": []}
    if not candidates:
        return regions, report
    with Image.open(image) as source:
        rgb = np.asarray(source.convert("RGB"))
    h, w = rgb.shape[:2]
    graphics = {g["id"]: g for g in design["graphics"]}
    hosts = {
        r["id"]: _selector(r, w, h) for r in regions if r["kind"] == "graphic" and not r.get("mask")
    }
    masks = {}
    deferred = {}
    group_text = defaultdict(list)
    for region in candidates:
        rid = region["id"]
        text = planned[rid]
        if len(region.get("boxes", [])) != 1 or region.get("polygons"):
            _fail(rid, "An explicit glyph mask is required for a multipart selector.")
        pad = max(3, round(min(w, h) * 0.004))
        tile, x, y = _patch(rgb, region["boxes"][0], pad, rid)
        gh, gw = tile.shape[:2]
        owners = [
            gid for gid, selector in hosts.items() if np.all(selector[y : y + gh, x : x + gw])
        ]
        declared = text.get("embedded_in")
        if not owners and not declared and np.percentile(_ring(tile, pad), 5) >= 242:
            continue  # A genuinely standalone word keeps its complete text selector.
        if len(owners) != 1 or (declared and owners[0] != declared):
            _fail(
                rid,
                "The measured glyph and its uniform border must fit inside one identified graphic.",
            )
        host_id = owners[0]
        local, n_core, midpoint, fill, ceiling = _measure_glyph(tile, pad, rid, text["text"])
        if not declared and min(fill) >= 242:
            continue  # Graphic selector crosses a free-standing word on white paper.
        mask = np.zeros((h, w), bool)
        mask[y : y + gh, x : x + gw] = local
        # The mask and image have different resize kernels. Leave a tiny
        # guard for the final-size antialias edge; pale fill is excluded by
        # the measured luminance floor of the local face at render scale.
        masks[rid] = (ndimage.binary_dilation(mask, iterations=2), ceiling)
        report["glyphs"].append(
            {
                "id": rid,
                "host_id": host_id,
                "source_pixels": int(local.sum()),
                "core_pixels": n_core,
                "fill_rgb": fill.astype(int).tolist(),
                "max_glyph_luma": ceiling,
            }
        )
        if text["beat_id"] != graphics[host_id]["beat_id"]:
            face = _enclosed_face(rgb, x, y, local, midpoint, fill, hosts[host_id], rid)
            key = (host_id, text["beat_id"])
            if any(np.any(used & face) for used in deferred.values()):
                _fail(rid, "Two delayed glyphs share a face without a uniquely separable cue.")
            if key in deferred:
                deferred[key] |= face
            else:
                deferred[key] = face
            group_text[key].append(rid)

    by_id = {r["id"]: dict(r) for r in regions}
    for rid, (mask, ceiling) in masks.items():
        by_id[rid].update(
            pixel_mode="all", mask=_store_mask(directory, mask), max_glyph_luma=ceiling
        )
        by_id[rid].pop("boxes", None)
    for (host_id, beat_id), face in deferred.items():
        group = group_text[host_id, beat_id]
        rid = "face_" + sha256((host_id + "/" + beat_id).encode()).hexdigest()[:16]
        if rid in by_id:
            _fail(rid, "The inferred face identifier conflicts with an authored region.")
        by_id[rid] = {
            "id": rid,
            "kind": "graphic",
            "pixel_mode": "all",
            "mask": _store_mask(directory, face),
            "description": "Original bounded face of the label's host, preserved inside the drawn rim.",
        }
        report["deferred_graphics"].append(
            {"id": rid, "host_id": host_id, "text_ids": group, "beat_id": beat_id}
        )
    for host_id in dict.fromkeys(key[0] for key in deferred):
        # Subtract only the recovered faces, retaining the corrected source
        # selector's original normalized edges at render resolution.
        allowed = np.ones((h, w), dtype=bool)
        for (owner, _), face in deferred.items():
            if owner == host_id:
                allowed &= ~face
        by_id[host_id]["mask"] = _store_mask(directory, allowed)
    return list(by_id.values()), report
