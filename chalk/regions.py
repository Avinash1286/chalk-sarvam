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
        layer = np.zeros_like(mask, np.uint8)
        layer[y : y + h, x : x + w] = hull
        rim = cv2.dilate(layer, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13)))
        selected = mask & ((layer > 0) | ((rim > 0) & ((val < 140) | (sat > base + 16))))
        if selected.sum() < 0.70 * area:
            yield selected


def _graphics(rgb, ink):
    for x, y, component in _islands(ink):
        h, w = component.shape
        local = rgb[y : y + h, x : x + w]
        if min(w, h) == 1 and (x == 0 or y == 0 or y + h == ink.shape[0] or x + w == ink.shape[1]):
            continue
        if local[component].min() > 205 and (min(h, w) < 4 or component.sum() < 80):
            continue
        # Disjoint color islands have priority over their parent. Small specks are
        # reassigned to the nearest real part when the ownership plane is extended.
        parts = sorted(_insets(local, component), key=lambda a: -int(a.sum()))
        for layer in parts:
            part = layer & component
            if part.sum() >= 80:
                component[part] = False
                yield x, y, part
        # The same thin bridge can run down the board (a tether, wire
        # or stem). Partition in native coordinates, never rotate the ink.
        vertical = h > w
        left = 0
        axis = component.T if vertical else component
        for right in [*_bridges(axis, vertical=vertical), axis.shape[1]]:
            part = axis[:, left:right]
            if part.sum() >= 24:
                if vertical:
                    yield x, y + left, part.T
                else:
                    yield x + left, y, part
            left = right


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


def measure(image: Image.Image, track: dict) -> Board:
    if image.mode != "RGB":
        image = Image.alpha_composite(
            Image.new("RGBA", image.size, "white"), image.convert("RGBA")
        ).convert("RGB")
    rgb = np.array(image)
    heading = track["heading"]["text"]
    labels = [item for cue in track["cues"] for item in cue["labels"]]
    names = [item["text"] for item in labels]
    by_layout = uses_indic_layout(heading, names)
    text = locate_text(rgb, heading, names)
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
    for j, (x, y, mask) in enumerate(_graphics(rgb, ink)):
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
    return Board(rgb, _expand(owner), parts, shift)
