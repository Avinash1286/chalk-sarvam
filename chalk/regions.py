"""Find distinct parts of an illustration without synthesizing or recoloring any ink."""

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from .lettering import locate_text, uses_indic_layout
from .run import RunError


@dataclass
class Board:
    pixels: np.ndarray
    owner: np.ndarray  # 1-based index in parts. Extends under the paper for Lanczos fringe.
    parts: list[dict]
    shift: int


def _move_heading(rgb, title):
    """Translate only the actual glyphs, preserving the source board on disk."""
    dark = title & cv2.inRange(rgb, (0, 0, 0), (159, 159, 159)).astype(bool)
    cols = np.flatnonzero(dark.any(axis=0))
    if not len(cols):
        return 0
    dx = round((rgb.shape[1] - 1 - int(cols[0]) - int(cols[-1])) / 2)
    if not dx:
        return 0
    y, x = np.nonzero(title)
    dest = x + dx
    if dest.min() < 0 or dest.max() >= rgb.shape[1]:
        return 0
    # Descenders can brush the first row of an illustration. Keep the measured
    # horizontal center and try the nearest clear baseline in the header band.
    # With no clear space, leave the lettering in place. Never overwrite artwork.
    # Keep pale shapes as obstacles. Isolated near-white paper noise and
    # compression specks (within seven levels of white) are not artwork.
    occupied = (cv2.inRange(rgb, (248, 248, 248), (255, 255, 255)) == 0) & ~title
    top, bottom = int(y.min()), int(y.max())
    for distance in range(1 + min(rgb.shape[0] // 20, (bottom - top + 1) // 3)):
        for dy in (0,) if not distance else (-distance, distance):
            if top + dy < 0 or bottom + dy >= rgb.shape[0]:
                continue
            if occupied[y + dy, dest].any():
                continue
            letters = rgb[y, x].copy()
            rgb[y, x] = 255
            title[y, x] = False
            title[y + dy, dest] = True
            rgb[y + dy, dest] = letters
            return dx
    return 0


def _islands(mask):
    n, ids, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    for i in range(1, n):
        x, y, w, h, pixels = stats[i].tolist()
        if pixels < 24:
            continue
        yield x, y, ids[y : y + h, x : x + w] == i


def _bridges(mask, *, vertical=False):
    """Cut a long narrow horizontal stroke where it joins a much wider shape."""
    h, w = mask.shape
    if w < 1.25 * h or h < 60:
        return []
    depth = h - mask.argmax(axis=0) - mask[::-1].argmax(axis=0)
    depth[~mask.any(axis=0)] = 0
    slender = (depth > 0) & (depth < h * (0.10 if vertical else 0.20))
    cuts = []
    for left, right in np.flatnonzero(np.diff(np.r_[False, slender, False])).reshape(-1, 2):
        if right - left < max(48, w * 0.18) or np.median(depth[left:right]) < 3:
            continue
        if left > w * 0.12 and max(depth[:left]) > h * 0.4:
            cuts.append(int(left))
        if right < w * 0.93 and max(depth[right:]) > h * 0.24:
            cuts.append(int(right))
    # A vertical connector belongs to the structure above it. Give the
    # attached object a new cue without creating a free-floating line.
    return cuts[-1:] if vertical else cuts


def _insets(rgb, mask):
    """Extract strongly colored details embedded in a paler body, including hollow rings."""
    area = mask.sum()
    if area < 1500:
        return
    _, sat, val = cv2.split(cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV))
    # Use the local fill as the baseline. A dark outline alone is not a separate object.
    base = np.median(sat[mask & (val > 80)]) if (mask & (val > 80)).any() else 255
    vivid = (sat >= max(94, base + 12)) & (val > 64) & mask
    vivid = cv2.morphologyEx(vivid.view(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    for x, y, part in _islands(vivid):
        h, w = part.shape
        if min(h, w) < 7 or part.sum() < 90 or part.sum() > 0.60 * area:
            continue
        if part.sum() < 0.12 * w * h or (part.sum() < 0.27 * w * h and max(w, h) > 3 * min(w, h)):
            continue
        # Fill only a closed contour, so an open curve cannot cut out its host.
        hull = np.zeros_like(part, np.uint8)
        contours, _ = cv2.findContours(
            part.view(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        cv2.drawContours(hull, contours, -1, 1, -1)
        # Dilation cannot reach beyond six pixels. On a board with
        # hundreds of dots, no dot needs a full-size copy of its host.
        left, top = max(x - 6, 0), max(y - 6, 0)
        roi = np.s_[top : y + h + 6, left : x + w + 6]
        layer = np.zeros_like(mask[roi], np.uint8)
        layer[y - top : y - top + h, x - left : x - left + w] = hull
        rim = cv2.dilate(layer, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13)))
        selected = mask[roi] & (
            (layer > 0) | ((rim > 0) & ((val[roi] < 140) | (sat[roi] > base + 16)))
        )
        if selected.sum() < 0.70 * area:
            yield left, top, selected


def _shared_support(mask):
    """A thin beam can connect two otherwise independent hanging objects."""
    height, width = mask.shape
    if min(height, width) < 100:
        return []
    top = height // 6
    occupied = mask[top:].any(axis=0)
    for a, b in np.flatnonzero(np.diff(np.r_[False, ~occupied, False])).reshape(-1, 2):
        if b - a < width * 0.20 or a < width * 0.10 or b > width * 0.90:
            continue
        middle = mask[:top, a:b]
        if not middle.any(axis=0).all() or middle.mean() > 0.4:
            continue
        if mask[height // 2 :, :a].any() and mask[height // 2 :, b:].any():
            return [int((a + b) // 2)]
    return []


def _repeated_fill(hsv, colored):
    """Find a second family of filled shapes, such as leaves touching a trunk."""
    hue = hsv[:, :, 0]
    common = np.bincount(hue[colored]).argmax()
    distance = cv2.absdiff(hue, int(common))
    accents = colored & (distance > 18) & (distance < 162)
    area = colored.sum()
    if not 0.08 * area < accents.sum() < 0.46 * area:
        return None
    selected = np.zeros_like(hue)
    count = 0
    for x, y, patch in _islands(accents):
        h, w = patch.shape
        if min(h, w) >= 20 and patch.sum() >= max(600, area * 0.015, w * h * 0.35):
            selected[y : y + h, x : x + w][patch] = 1
            count += 1
    if count < 2:
        return None
    # Use a small pen-width margin to include outlines, but keep the other
    # colored interior (and every pixel beyond the edge) on its own cue.
    painted = cv2.dilate(selected, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13)))
    return (painted > 0) & (accents | ~colored)


def _painted_bodies(rgb, mask):
    """Separate substantial color fills joined by dark pen strokes.

    Require independent non-overlapping interiors and attach the intervening
    outline to the nearest interior. Keep nested details on their host.
    """
    h, w = mask.shape
    if min(h, w) < 75 or (area := int(mask.sum())) < 8000:
        return
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    colored = mask & (hsv[:, :, 1] >= 48) & (hsv[:, :, 2] > 86)
    # Erosion selects seeds only. The output retains every native ink pixel.
    kernel = np.ones((5, 5), np.uint8)
    color_area = int(colored.sum())
    if color_area >= area * 0.36:
        repeated = _repeated_fill(hsv, colored)
        if repeated is not None:
            yield mask & ~repeated
            yield mask & repeated
            return
        core = cv2.erode(colored.view(np.uint8), kernel)
    elif color_area < area * 0.03:
        # A broad shadow can touch its silhouette and share its contour.
        value = hsv[:, :, 2]
        dark = cv2.erode((mask & (value < 75)).view(np.uint8), kernel)
        grey = cv2.erode((mask & (value > 95) & (value < 195)).view(np.uint8), kernel)
        if min(cv2.countNonZero(dark), cv2.countNonZero(grey)) < area * 0.2:
            return
        core = dark | grey
    else:
        return
    regions = []
    for x, y, part in _islands(core):
        ph, pw = part.shape
        if part.sum() < max(600, area * 0.06) or min(ph, pw) < 20:
            continue
        for u, v, other in regions:
            oh, ow = other.shape
            overlap_x = min(x + pw, u + ow) - max(x, u)
            overlap_y = min(y + ph, v + oh) - max(y, v)
            if overlap_x > 0.35 * min(pw, ow) and overlap_y > 0.35 * min(ph, oh):
                return
        regions.append((x, y, part))
    if len(regions) < 2:
        return
    seeds = np.ones_like(core)
    for x, y, part in regions:
        ph, pw = part.shape
        seeds[y : y + ph, x : x + pw][part] = 0
    _, owners = cv2.distanceTransformWithLabels(
        seeds, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_CCOMP
    )
    for i in range(1, len(regions) + 1):
        owned = (owners == i) & mask
        if owned.any():
            yield owned


def _outlined_path(rgb, mask):
    """Recover a dark line crossing a thin colored ring without redrawing it."""
    h, w = mask.shape
    if min(h, w) < 120 or not 0.6 <= w / h <= 1.7:
        return
    area = int(mask.sum())
    if area > 0.16 * w * h or area < 2000:
        return
    colored = (np.ptp(rgb, axis=2) > 70) & mask
    if not 0.15 * area < int(colored.sum()) < 0.8 * area:
        return
    # Require the color itself to trace almost the entire boundary. A
    # pie chart, open arc or a handful of colored dots is not a ring.
    hull = cv2.convexHull(cv2.findNonZero(colored.view(np.uint8)))
    if cv2.contourArea(hull) < 0.54 * w * h:
        return
    disk = np.zeros_like(mask, np.uint8)
    cv2.fillConvexPoly(disk, hull, 1)
    edge = cv2.morphologyEx(disk, cv2.MORPH_GRADIENT, np.ones((5, 5), np.uint8)).astype(bool)
    rim = cv2.dilate(colored.view(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    if not edge.any() or rim[edge].mean() < 0.55:
        return
    paths = mask & ~rim
    inner = paths & disk.astype(bool)
    outer = paths & ~disk.astype(bool)
    if int(inner.sum()) < area * 0.12:
        return
    pieces = [inner]
    for x, y, stroke in _islands(outer):
        height, width = stroke.shape
        if stroke.sum() >= 256 and max(width, height) > 0.14 * min(h, w):
            layer = np.zeros_like(mask)
            layer[y : y + height, x : x + width] = stroke
            pieces.append(layer)
    if len(pieces) > 5:
        return  # Numerous short strokes are not one crossing.
    yield mask & ~np.logical_or.reduce(pieces)
    yield from pieces


def _components(rgb, ink, *, layered=False):
    for x, y, component in _islands(ink):
        h, w = component.shape
        local = rgb[y : y + h, x : x + w]
        if min(w, h) == 1 and (x == 0 or y == 0 or y + h == ink.shape[0] or x + w == ink.shape[1]):
            continue
        if local[component].min() > 205 and (min(h, w) < 4 or component.sum() < 80):
            continue
        # Disjoint color islands have priority over their parent. Small specks are
        # reassigned to the nearest real part when the ownership plane is extended.
        parts = sorted(_insets(local, component), key=lambda a: -int(a[2].sum()))
        for left, top, layer in parts:
            target = component[top : top + layer.shape[0], left : left + layer.shape[1]]
            part = layer & target
            if part.sum() >= 80:
                target[part] = False
                yield x + left, y + top, part
        # The same thin bridge can run down the board (a tether, wire
        # or stem). Partition in native coordinates, never rotate the ink.
        supports = _shared_support(component) if layered else []
        vertical = h > w and not supports
        left = 0
        axis = component.T if vertical else component
        cuts = supports or _bridges(axis, vertical=vertical)
        if layered and not cuts:
            bodies = list(_painted_bodies(local, component))
            if bodies:
                for body in bodies:
                    yield x, y, body
                continue
        for right in [*cuts, axis.shape[1]]:
            part = axis[:, left:right]
            if part.sum() >= 24:
                if vertical:
                    yield x, y + left, part.T
                else:
                    yield x + left, y, part
            left = right


def _graphics(rgb, ink, *, layered=False):
    for x, y, mask in _components(rgb, ink, layered=layered):
        if layered and min(mask.shape) >= 120:
            # A thin path can exit the ring through a bridge, so examine
            # each side of a cut in its own tight coordinate frame.
            a, b, w, h = cv2.boundingRect(mask.view(np.uint8))
            patch = rgb[y + b : y + b + h, x + a : x + a + w]
            paths = list(_outlined_path(patch, mask[b : b + h, a : a + w]))
            if paths:
                for path in paths:
                    yield x + a, y + b, path
                continue
        yield x, y, mask


def _branches(mask):
    """Separate a fan of narrow offshoots from its solid central body."""
    a, b, w, h = cv2.boundingRect(mask.view(np.uint8))
    short = min(w, h)
    if short < 220:
        return
    local = mask[b : b + h, a : a + w]
    area = int(local.sum())
    if not 0.14 < area / (w * h) < 0.65:
        return
    radius = int(0.06 * short)
    padded = cv2.copyMakeBorder(local.view(np.uint8), 1, 1, 1, 1, cv2.BORDER_CONSTANT)
    depth = cv2.distanceTransform(padded, cv2.DIST_L2, 5)[1:-1, 1:-1]
    if depth.max() < 2 * radius:
        return
    core_distance = cv2.distanceTransform((depth < radius).view(np.uint8), cv2.DIST_L2, 5)
    arms = []
    for x, y, arm in _islands((core_distance > radius) & local):
        length = max(arm.shape)
        if length > 0.2 * short and area * 0.008 < arm.sum() < radius * length:
            arms.append((a + x, b + y, arm))
    if len(arms) >= 3:
        yield from arms


def _expand(owner):
    # A single partition, not separate dilations. Two adjacent masks can never
    # both claim the same font edge after resizing to the output frame.
    if not owner.any():
        raise RunError("There are no measurable graphics on this board.")
    _, labels = cv2.distanceTransformWithLabels(
        (owner == 0).view(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
    )
    lookup = np.empty(int(labels.max()) + 1, dtype=owner.dtype)
    marked = owner > 0
    lookup[labels[marked]] = owner[marked]
    return lookup[labels]


def measure(image: Image.Image, track: dict, *, layered: bool = False) -> Board:
    if image.mode != "RGB":
        image = Image.alpha_composite(
            Image.new("RGBA", image.size, "white"), image.convert("RGBA")
        ).convert("RGB")
    rgb = np.array(image)
    heading = track["heading"]["text"]
    labels = [item for cue in track["cues"] for item in cue["labels"]]
    names = [item["text"] for item in labels]
    by_layout = uses_indic_layout(heading, names)
    text = locate_text(rgb, heading, names, True) if layered else locate_text(rgb, heading, names)
    title = bool(heading and text and text[0][0] == heading)
    shift = _move_heading(rgb, text[0][1]) if title else 0
    owner = np.zeros(rgb.shape[:2], np.int32)
    parts = []
    for i, (name, mask) in enumerate(text):
        owner[mask] = len(parts) + 1
        x, y, w, h = cv2.boundingRect(mask.view(np.uint8))
        is_title = title and i == 0
        entry = (
            next((label for label in labels if label["text"] == name), None)
            if not is_title
            else None
        )
        if entry is not None:
            labels.remove(entry)
        parts.append(
            dict(
                id=f"t{i + 1:03}",
                kind="text",
                text=name,
                title=is_title,
                start_sample=0 if is_title else entry["start_sample"] if entry else None,
                box=[x, y, x + w, y + h],
            )
        )
        if by_layout:
            parts[-1]["text_source"] = "layout" if name else "unassigned"
    # Neutral edge noise and anti-aliasing are not independent teaching objects.
    ink = (cv2.inRange(rgb, (230, 230, 230), (255, 255, 255)) == 0) & (owner == 0)

    def add_graphic(x, y, mask, parent=None):
        j = len(parts) - len(text)
        h, w = mask.shape
        owner[y : y + h, x : x + w][mask] = len(parts) + 1
        left, top, width, height = cv2.boundingRect(mask.view(np.uint8))
        colors = rgb[y : y + h, x : x + w][mask]
        colored = colors[np.ptp(colors, axis=1) > 40]
        rep = np.median(colored if len(colored) > len(colors) * 0.1 else colors, axis=0).astype(int)
        parts.append(
            dict(
                id=f"g{j + 1:03}",
                kind="graphic",
                rgb=rep.tolist(),
                pixels=int(mask.sum()),
                box=[x + left, y + top, x + left + width, y + top + height],
            )
        )
        if parent is not None:
            parts[-1]["branch_of"] = parent
        return parts[-1]["id"]

    for x, y, mask in _graphics(rgb, ink, layered=layered):
        arms = list(_branches(mask)) if layered else []
        for a, b, arm in arms:
            h, w = arm.shape
            mask[b : b + h, a : a + w][arm] = False
        base = add_graphic(x, y, mask)
        for a, b, arm in arms:
            add_graphic(x + a, y + b, arm, base)
    return Board(rgb, _expand(owner), parts, shift)
