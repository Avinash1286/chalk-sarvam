"""Keep free, moving and captured markers on their respective spoken cues."""

import re
from dataclasses import dataclass

import cv2
import numpy as np

from . import pixel_cache
from .glyph_recovery import _store_mask
from .local_inspect import CORE_INK_THRESHOLD

_MARKERS = re.compile(r"\b(?:dots|particles|markers|droplets|beads)\b", re.I)
_GAP = re.compile(r"\b(?:gap|cleft|space between|channel between)\b", re.I)
_FREE = re.compile(r"\b(?:free|floating|drifting|flowing|suspended)\b", re.I)
_CAPTURE = re.compile(
    r"\b(?:seated|docked|bound|attached|trapped|captured|caught|stuck)\s+(?:in|on|to|by|at)\s+",
    re.I,
)
_POINT = re.compile(r"\b(?:circular|round|dot|circle|point|marker)\b", re.I)
_MOTION = re.compile(
    r"\b(?:pulse|impulse|moving|moves|travel(?:s|ing|ling)?|sliding|rolling)\b", re.I
)
_TRACK = re.compile(r"\b(?:along|on|down|across)\s+", re.I)


def _named_host(description, relation):
    """Use the explicitly named object of a relation, never its color or a topic guess."""
    match = relation.search(description)
    if not match or re.search(r"\b(?:not|never|without)\b", description, re.I):
        return None
    phrase = re.split(
        r"[,.;:(]|\b(?:on|in|at|with|of|from|to|near)\b",
        description[match.end() :],
        maxsplit=1,
        flags=re.I,
    )[0]
    words = re.findall(r"\b[a-z]{3,}\b", phrase, re.I)
    return re.compile(rf"\b{words[-1]}\b", re.I) if words else None


@dataclass
class _Group:
    ids: list[int]
    diameter: float
    color: np.ndarray
    flanks: np.ndarray
    top: int
    bottom: int


def _cluster(rgb, labels, stats, outer, owner, target):
    """Require a distinct, repeated color pair either side of the free ink."""
    surfaces, dots = [], []
    for index in np.unique(labels[owner]):
        if index not in outer:
            continue
        x, y, w, h, area = stats[index]
        if area < 40:
            continue
        box = np.s_[y : y + h, x : x + w]
        part = labels[box] == index
        if not owner[box][part].all():
            continue
        colors = rgb[box]
        if area > rgb.shape[0] * rgb.shape[1] * 0.006:
            surfaces.append((x, y, w, h, np.median(colors[part], axis=0)))
            continue
        if max(w, h) > rgb.shape[0] * 0.06:
            continue
        core = part & (colors.min(axis=2) < 180)
        _, _, cw, ch = cv2.boundingRect(core.view(np.uint8))
        if (
            min(cw, ch) < 6
            or min(cw, ch) < 0.85 * max(cw, ch)
            or not 0.68 <= core.sum() / (cw * ch) <= 0.87
        ):
            continue
        color = np.median(colors[core], axis=0)
        if np.ptp(color) > 55 and np.max(np.abs(color - target)) <= 70:
            dots.append((index, cw, color))
    if len(surfaces) != 2 or len(dots) < 3:
        return None
    left, right = sorted(surfaces, key=lambda s: s[0])
    top = max(left[1], right[1])
    bottom = min(left[1] + left[3], right[1] + right[3])
    flank_colors = np.stack([left[-1], right[-1]])
    if np.max(np.abs(left[-1] - right[-1])) < 40:
        return None
    ids, diameters, colors = zip(*dots, strict=True)
    if min(diameters) < max(diameters) * 0.75 or np.ptp(colors, axis=0).max() > 30:
        return None
    for index in ids:
        x, y, w, h, _ = stats[index]
        if not (left[0] + left[2] < x and x + w < right[0] and top < y and y + h < bottom):
            return None
    return _Group(
        list(ids), float(np.median(diameters)), np.median(colors, axis=0), flank_colors, top, bottom
    )


def _masked_graphics(board, regions):
    if (
        not isinstance(board, dict)
        or not isinstance(board.get("design"), dict)
        or not isinstance(board.get("scene"), dict)
    ):
        return None
    graphics = board["design"].get("graphics")
    beats = board["scene"].get("beats")
    if (
        not isinstance(graphics, list)
        or not isinstance(beats, list)
        or not all(isinstance(b, dict) and isinstance(b.get("id"), str) for b in beats)
    ):
        return None
    ranks = {beat["id"]: i for i, beat in enumerate(beats)}
    if len(ranks) != len(beats) or any(
        not isinstance(g, dict)
        or not all(isinstance(g.get(k), str) for k in ("description", "id", "beat_id", "kind"))
        or g["beat_id"] not in ranks
        for g in graphics
    ):
        return None
    if any(
        not isinstance(r, dict)
        or not isinstance(r.get("id"), str)
        or not r.get("mask")
        or r.get("box")
        or r.get("polygon")
        or r.get("pixel_mode") != "all"
        or r.get("boxes")
        or r.get("polygons")
        for r in regions
    ):
        return None
    ids = {g["id"] for g in graphics}
    if len(ids) != len(graphics) or len({r["id"] for r in regions}) != len(regions):
        return None
    if any(r["id"] in ids and r.get("kind") != "graphic" for r in regions):
        return None
    return graphics, ranks


def separate_markers(png, board, regions, root):
    """Move complete components only, never synthesize or edit any painted pixels."""
    context = _masked_graphics(board, regions)
    if not context:
        return None
    graphics, ranks = context
    groups = [
        g
        for g in graphics
        if g["kind"] == "illustration"
        and _MARKERS.search(g["description"])
        and _GAP.search(g["description"])
    ]
    if len(groups) != 1:
        return None
    target = groups[0]
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(target.get("fill_color", ""))):
        return None
    sources = [
        g
        for g in graphics
        if g["kind"] == "illustration"
        and ranks[g["beat_id"]] < ranks[target["beat_id"]]
        and _GAP.search(g["description"])
        and not _MARKERS.search(g["description"])
    ]
    if not sources:
        return None
    late = target["id"]
    by_id = {r["id"]: r for r in regions}
    if late not in by_id or by_id[late].get("kind") != "graphic":
        return None
    rgb, src = pixel_cache.board(png).rgb_content()
    b = pixel_cache.mask(by_id[late]["mask"]) >= 128
    if b.shape != src.shape:
        return None
    _, labels, stats, _ = pixel_cache.components(src)
    # External contours exclude markers in closed white pockets as well as
    # particles connected to the outlines or flat fills of other objects.
    contours, _ = cv2.findContours(src.view(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    outer = {labels[y, x] for c in contours for x, y in c[0]}
    fill = np.array(list(bytes.fromhex(target["fill_color"][1:])))
    ref = _cluster(rgb, labels, stats, outer, b, fill)
    if not ref:
        return None
    matches = []
    for source in sources:
        early = source["id"]
        if early not in by_id or by_id[early].get("kind") != "graphic":
            continue
        a = pixel_cache.mask(by_id[early]["mask"]) >= 128
        if a.shape != src.shape:
            return None
        copy = _cluster(rgb, labels, stats, outer, a, fill)
        if (
            copy
            and copy.bottom < ref.top
            and np.abs(copy.flanks - ref.flanks).max() <= 25
            and np.abs(copy.color - ref.color).max() <= 20
            and 0.75 <= copy.diameter / ref.diameter <= 1.3
        ):
            matches.append((early, copy, a))
    if len(matches) != 1:
        return None
    early, copy, a = matches[0]
    selected = np.isin(labels, copy.ids)
    # Reserve a resampling fringe without crossing into any other ink.
    pad = cv2.dilate(selected.view(np.uint8), np.ones((7, 7), np.uint8)).view(bool)
    move = (selected | (pad & ~src)) & a
    for r in regions:
        other = pixel_cache.mask(r["mask"])
        if other.shape != src.shape or (r["id"] != early and (move & (other >= 128)).any()):
            return None
    updated = {
        early: _store_mask(root / "markers", a & ~move),
        late: _store_mask(root / "markers", b | move),
    }
    return [dict(r, mask=updated[r["id"]]) if r["id"] in updated else r for r in regions], len(
        copy.ids
    )


def _pigment(rgb, swatch):
    """Find flat interiors by circular hue distance, including antialiased edges."""
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    ref = cv2.cvtColor(np.uint8([[swatch]]), cv2.COLOR_RGB2HSV)[0, 0]
    if ref[1] < 85:
        return None
    distance = np.abs(hsv[:, :, 0].astype(np.int16) - int(ref[0]))
    return (np.minimum(distance, 180 - distance) <= 9) & (hsv[:, :, 1] > 80) & (hsv[:, :, 2] > 70)


def _approach(x, y, tx, ty):
    """Free centers lie to one side, within the span of the captured row."""
    return (x.max() < tx.min() or tx.max() < x.min()) and ty.min() < y.min() <= y.max() < ty.max()


def separate_binding(png, board, regions, root):
    """Separate free markers from matching ones captured on a named surface."""
    context = _masked_graphics(board, regions)
    if not context:
        return None
    items, order = context
    graphics = [g for g in items if g["kind"] == "illustration"]
    bound = [
        g
        for g in graphics
        if _MARKERS.search(g["description"]) and _CAPTURE.search(g["description"])
    ]
    if len(bound) != 1:
        return None
    site = bound[0]
    host_name = _named_host(site["description"], _CAPTURE)
    pigment = site.get("fill_color", "")
    if not host_name or not re.fullmatch(r"#[0-9a-fA-F]{6}", str(pigment)):
        return None
    gaps = [
        g
        for g in graphics
        if str(g.get("fill_color", "")).lower() == pigment.lower()
        and g != site
        and _MARKERS.search(g["description"])
        and (_GAP.search(g["description"]) or _FREE.search(g["description"]))
    ]
    if len(gaps) != 1:
        return None
    gap = gaps[0]
    hosts = [g for g in graphics if g not in (gap, site) and host_name.search(g["description"])]
    if len(hosts) != 1:
        return None
    receiver = hosts[0]
    if not order[receiver["beat_id"]] < order[gap["beat_id"]] < order[site["beat_id"]]:
        return None
    ids = {r["id"] for r in regions}
    if not {receiver["id"], gap["id"], site["id"]} <= ids:
        return None
    rgb, src = pixel_cache.board(png).rgb_content()
    colors = _pigment(rgb, list(bytes.fromhex(pigment[1:])))
    if colors is None:
        return None
    masks = {r["id"]: pixel_cache.mask(r["mask"]) >= 128 for r in regions}
    if any(m.shape != src.shape for m in masks.values()):
        return None
    host = masks[receiver["id"]]
    _, ink, stats, _ = pixel_cache.components(src)
    n, labels, areas, centers = cv2.connectedComponentsWithStats((colors & src).view(np.uint8))
    detached, attached = [], []
    for i in range(1, n):
        x, y, w, h, area = areas[i]
        if (
            min(w, h) < 6
            or max(w, h) > rgb.shape[0] * 0.065
            or min(w, h) < 0.7 * max(w, h)
            or not 0.53 * w * h <= area <= 0.94 * w * h
        ):
            continue
        cx, cy = centers[i].round().astype(int)
        component = ink[cy, cx]
        if not component or labels[cy, cx] != i:
            continue
        surface = stats[component, cv2.CC_STAT_AREA]
        if surface <= 3 * area:
            detached.append((component, cx, cy, area))
        elif surface > src.size * 0.01 and host[cy, cx]:
            attached.append((i, cx, cy, area))
    if len(detached) < 3 or len(attached) < 2:
        return None
    # Accept either orientation. Ambiguous or interleaved groups remain untouched.
    _, dx, dy, da = np.array(detached).T
    _, ax, ay, aa = np.array(attached).T
    sizes = np.r_[da, aa]
    if (
        sizes.min() < 0.55 * sizes.max()
        or not (_approach(dx, dy, ax, ay) or _approach(dy, dx, ay, ax))
        or masks[gap["id"]][dy, dx].sum() < len(dx) * 0.5
    ):
        return None
    free = np.isin(ink, [d[0] for d in detached])
    seated = np.isin(labels, [d[0] for d in attached])
    if (seated & ~host).any():
        return None
    if (masks[site["id"]] & src & ~free).sum() > 0.05 * free.sum():
        return None
    if any((masks[t["id"]] & (free | seated)).any() for t in regions if t.get("kind") != "graphic"):
        return None
    updated = []
    for r in regions:
        old = masks[r["id"]]
        new = old & ~(free | seated)
        if r["id"] == gap["id"]:
            new |= free
        if r["id"] == site["id"]:
            new |= seated
        if np.array_equal(new, old):
            updated.append(r)
        else:
            updated.append(dict(r, mask=_store_mask(root / "binding", new)))
    return updated, len(attached)


def moving_point(graphics):
    """Only consider a single explicit point in motion on a named object."""
    pulses = [
        g
        for g in graphics
        if g.get("kind") == "illustration"
        and isinstance(g.get("description"), str)
        and _POINT.search(g["description"])
        and _MOTION.search(g["description"])
    ]
    if len(pulses) == 1 and _named_host(pulses[0]["description"], _TRACK):
        return pulses[0]
    return None


def joined_tip(png, board, regions, root, *, point_box=None):
    """Keep a moving point and the short end it occludes on the same cue.

    Never fill a gap with invented pixels. If withholding a round pulse splits
    the host stroke, finish the short distal end when the pulse arrives.
    """
    context = _masked_graphics(board, regions)
    if not context:
        return None
    graphics, ranks = context
    pulse = moving_point(graphics)
    if not pulse:
        return None
    host_name = _named_host(pulse["description"], _TRACK)
    pigment = pulse.get("fill_color", "")
    by_id = {r["id"]: r for r in regions}
    if (
        not host_name
        or pulse["id"] not in by_id
        or not re.fullmatch(r"#[0-9a-fA-F]{6}", str(pigment))
    ):
        return None
    rgb, src = pixel_cache.board(png).rgb_content()
    late = pixel_cache.mask(by_id[pulse["id"]]["mask"]) >= 128
    hit = _pigment(rgb, list(bytes.fromhex(pigment[1:])))
    if hit is None or late.shape != src.shape:
        return None
    _, label, stats, centers = cv2.connectedComponentsWithStats((hit & src).view(np.uint8))
    candidates = np.unique(label[late & hit & src])
    candidates = [i for i in candidates if i and stats[i, 4] >= 40]
    if len(candidates) != 1:
        return None
    i = candidates[0]
    _, _, w, h, area = stats[i]
    if min(w, h) < 0.75 * max(w, h) or area < 0.55 * w * h or max(w, h) > src.shape[0] * 0.08:
        return None
    cx, cy = centers[i].round().astype(int)
    if point_box is not None:
        left, top, right, bottom = point_box
        if not (
            left <= cx * 1000 / src.shape[1] <= right and top <= cy * 1000 / src.shape[0] <= bottom
        ):
            return None
    _, parts, geometry, _ = pixel_cache.components(src)
    parent = parts[cy, cx]
    if not parent or geometry[parent, 4] < area * 12:
        return None
    body = parts == parent
    if point_box is not None and (rgb[late & ~body] < CORE_INK_THRESHOLD).any():
        return None  # A separate painted component also claimed this cue.
    hosts = []
    for item in graphics:
        if (
            item["id"] in by_id
            and item["kind"] == "illustration"
            and host_name.search(item["description"])
            and ranks[item["beat_id"]] < ranks[pulse["beat_id"]]
        ):
            mask = pixel_cache.mask(by_id[item["id"]]["mask"]) >= 128
            if mask.shape == src.shape and not (body & ~(mask | late)).any():
                hosts.append((item["id"], mask))
    if len(hosts) != 1:
        return None
    rid, early = hosts[0]
    # A narrow antialias fringe around the pigment may still bridge the stroke.
    cut = cv2.dilate((label == i).view(np.uint8), np.ones((5, 5), np.uint8)).view(bool)
    _, split, boxes, _ = cv2.connectedComponentsWithStats((body & ~cut).view(np.uint8))
    remaining = sorted(
        (j for j in range(1, len(boxes)) if boxes[j, 4] > area * 0.05), key=lambda j: boxes[j, 4]
    )
    if len(remaining) != 2:
        return None
    tip, main = remaining
    if (
        not area * 0.5 <= boxes[tip, 4] <= boxes[main, 4] * 0.15
        or (body & late & ~cut).sum() > area
    ):
        return None
    after = body & (split != main)
    if np.array_equal(late & body, after):
        return None
    replace = {
        rid: _store_mask(root / "pulse", (early & ~body) | (body & ~after)),
        pulse["id"]: _store_mask(root / "pulse", (late & ~body) | after),
    }
    return [dict(r, mask=replace[r["id"]]) if r["id"] in replace else r for r in regions], int(
        boxes[tip, 4]
    )


def separate_shading(png, board, regions, root):
    """Show a complete enclosure before a later cue shades a portion of it."""
    context = _masked_graphics(board, regions)
    if not context:
        return None
    graphics, ranks = context
    candidates = []
    for part in graphics:
        desc = part["description"]
        if (
            part["kind"] != "illustration"
            or not re.search(r"\b(?:shaded|filled|colou?red|shading)\b", desc, re.I)
            or not re.search(
                r"\b(?:hal(?:f|ves)|quarter[s]?|semicircle|portion|sector|quadrant[s]?|third[s]?|fraction)\b",
                desc,
                re.I,
            )
            or not re.fullmatch(r"#[0-9a-fA-F]{6}", str(part.get("fill_color")))
        ):
            continue
        for host in graphics:
            if host["kind"] != "illustration" or ranks[host["beat_id"]] >= ranks[part["beat_id"]]:
                continue
            # Require a common named shape and a nested plan. A caption or
            # separately boxed example cannot take pixels from a neighbor.
            if not any(
                re.search(rf"\b{name}\b", host["description"], re.I)
                for name in re.findall(
                    r"\b(?:circle|square|rectangle|bar|disc|disk|triangle|strip|grid|oval)\b",
                    desc.lower(),
                )
            ):
                continue
            a, b = host.get("bounds"), part.get("bounds")
            if (
                not a
                or not b
                or not all(
                    k in box and isinstance(box[k], (float, int))
                    for box in (a, b)
                    for k in ("x", "y", "width", "height")
                )
            ):
                continue
            if (
                all(
                    a[k] - 5 <= b[k] and b[k] + b[size] <= a[k] + a[size] + 5
                    for k, size in (("x", "width"), ("y", "height"))
                )
                and b["width"] * b["height"] < 0.9 * a["width"] * a["height"]
            ):
                candidates.append((host["id"], part["id"], part["fill_color"]))
    if len(candidates) != 1:
        return None
    early, late, color = candidates[0]
    ids = {r["id"]: r for r in regions}
    if not {early, late} <= ids.keys():
        return None
    rgb = pixel_cache.rgb(png)
    paint = _pigment(rgb, list(bytes.fromhex(color[1:])))
    if paint is None:
        return None
    a = pixel_cache.mask(ids[early]["mask"]) >= 128
    b = pixel_cache.mask(ids[late]["mask"]) >= 128
    if a.shape != paint.shape or b.shape != paint.shape or (a & b).any():
        return None
    dark = cv2.inRange(rgb, (0, 0, 0), (145, 145, 145))
    contours, _ = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    proposals = []
    for contour in contours:
        area = cv2.contourArea(contour)
        if area < 0.025 * paint.size:
            continue
        inside = np.zeros_like(dark)
        cv2.drawContours(inside, [contour], 0, 1, cv2.FILLED)
        shared = (inside > 0) & (a | b)
        count = shared.sum()
        if count < 0.85 * area or (shared & a).sum() < 0.14 * area:
            continue
        owned = shared & b
        if owned.sum() < 0.12 * area or (owned & paint).sum() < 0.74 * owned.sum():
            continue
        # Keep line art, including the perimeter and any subdivisions, on
        # the earlier figure. A separately cued divider has its own mask.
        move = owned & ~paint
        if (move & (dark > 0)).sum() < 0.004 * area:
            continue
        proposals.append((move, shared & a & paint))
    if len(proposals) != 1:
        return None
    move, later = proposals[0]
    replace = {
        early: _store_mask(root / "shading", (a | move) & ~later),
        late: _store_mask(root / "shading", (b | later) & ~move),
    }
    return [dict(r, mask=replace[r["id"]]) if r["id"] in replace else r for r in regions], int(
        move.sum() + later.sum()
    )
