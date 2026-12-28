"""Resolve measured graphic groups against the director and the spoken lesson."""

import colorsys
import re
from collections import defaultdict
from itertools import pairwise

import numpy as np
from scipy.optimize import linear_sum_assignment

from .alignment import SAMPLE_RATE
from .brief import contains_name
from .run import RunError


def _tokens(s):
    return {w.removesuffix("s") for w in re.findall("[a-z]+", s.lower()) if len(w) > 2}


def _colors(rgb):
    h, s, v = colorsys.rgb_to_hsv(*(n / 255 for n in rgb))
    if s < 0.09 or v < 0.16:
        return {"black", "grey", "gray"}
    if 12 <= h * 360 < 43:
        return {"orange", "peach"} if s < 0.63 else {"orange", "amber"}
    for edge, names in [
        (12, "red coral pink"),
        (69, "yellow gold"),
        (163, "green mint lime"),
        (188, "teal turquoise cyan"),
        (252, "blue sky navy"),
        (301, "purple violet lavender"),
        (346, "pink magenta"),
        (361, "red coral"),
    ]:
        if h * 360 < edge:
            return set(names.split())
    return set()


def _position(text):
    words = _tokens(text)
    if "left" in words:
        return 0.11 if "far" in words else 0.33 if "center" in words else 0.2
    if "right" in words:
        return 0.89 if "far" in words else 0.67 if "center" in words else 0.8
    if words & {"middle", "center", "centre"}:
        return 0.5
    return None


def _shape(part, width, height, *, layered=False):
    x, y, r, b = part["box"]
    long = max(r - x, b - y)
    short = min(r - x, b - y)
    if long < 0.055 * min(width, height):
        return "dot"
    if layered and part["pixels"] > long * height * 0.055 and long < 6 * short:
        # A solid, upright figure can be tall enough to resemble a shaft.
        # Account for its painted thickness before calling it a line.
        return "body"
    if long >= 3 * short:
        return "line"
    if long < width * 0.12 and short > 0.73 * long:
        return "round"
    return "body"


def _clusters(group, width, height):
    """Keep two distant collections of similar accents independently teachable."""
    if len(group) >= 4:
        for axis, scale in ((0, width), (1, height)):
            ranked = sorted(group, key=lambda p: p["box"][axis])
            near = ranked[0]["box"][axis + 2]
            for i in range(2, len(ranked) - 1):
                near = max(near, ranked[i - 1]["box"][axis + 2])
                if ranked[i]["box"][axis] - near > scale * 0.12:
                    return [ranked[:i], ranked[i:]]
    return [group]


def _groups(parts, hosts, width, height, *, layered=False):
    # Repeated small shapes (a collection of dots, pips, etc.) are a single
    # visual sentence. Disconnected parts on opposite sides stay independent.
    groups = defaultdict(list)
    for p in parts:
        x, y, r, b = p["box"]
        shape = _shape(p, width, height, layered=layered)
        k = (
            shape,
            tuple(sorted(_colors(p["rgb"]))),
            hosts[p["id"]]["id"]
            if hosts[p["id"]]
            else (round((x + r) / width), round((y + b) / height)),
        )
        host = hosts[p["id"]]
        if host and max(r - x, b - y) < width * 0.10 and shape != "line":
            # A painted edge may split one of a series of small insets.
            # Keep those pieces with their peers even if the aspect ratios differ.
            k = ("inset", k[1], host["id"])
        elif shape not in ("dot", "round"):
            k = p["id"]
        groups[k].append(p)
    if layered:
        return [c for g in groups.values() for c in _clusters(g, width, height)]
    return list(groups.values())


def host_for(part, parts):
    """Prefer a much larger surrounding shape to unrelated nearby marks."""
    x, y, r, b = part["box"]

    def contains(g):
        if g["id"] == part.get("branch_of"):
            return False
        a, c, u, v = g["box"]
        return (
            g["pixels"] >= 4 * part["pixels"]
            and a <= x + 5
            and c <= y + 5
            and u >= r - 5
            and v >= b - 5
        )

    return min(filter(contains, parts), key=lambda g: g["pixels"], default=None)


def _aliases(colors, palette):
    aliases = set()
    if isinstance(palette, dict):
        for k, v in palette.items():
            if isinstance(v, str) and colors & _tokens(v):
                aliases.update(_tokens(k))
    return aliases - {"the", "and", "with", "from", "into", "for", "that", "this", "its"}


def word_anchors(parts, assignment, track, palette):
    """Start distinct accent marks on their noun within a long spoken phrase."""
    cues = {c["beat_id"]: c for c in track["cues"]}
    anchors = {}
    accent_size = 0.02 * sum(p["pixels"] for p in parts)
    for p in parts:
        pid = p["id"]
        cue = cues[assignment[pid]]
        # Leave the opening composition and structural outlines on the phrase.
        if cue is track["cues"][0] or p["pixels"] > accent_size:
            continue
        aliases = _aliases(_colors(p["rgb"]), palette)
        for word in track["words"]:
            t = word["start_sample"]
            if not cue["start_sample"] <= t < cue["end_sample"]:
                continue
            if _tokens(word["text"]) & aliases:
                if (
                    t - cue["start_sample"] >= SAMPLE_RATE // 2
                    and cue["end_sample"] - t >= SAMPLE_RATE
                ):
                    anchors[pid] = word["text"].strip(".,?!:;")
                break
    return anchors


def nearby(text, graphics):
    left, t, r, b = text["box"]

    def distance(g):
        x, y, u, v = g["box"]
        dx, dy = max(x - r, left - u, 0), max(y - b, t - v, 0)
        centers = np.hypot(x + u - left - r, y + v - t - b) * 0.5
        return np.hypot(dx, dy) + 0.35 * centers - 50 * int(dx == 0 or dy == 0)

    return min(graphics, key=distance)["id"]


def _label_targets(labels, parts, beats, width):
    # Only anchor a nearby, unambiguous object when the label's actual
    # spoken name is present. A generic caption may describe a whole board.
    def close(label, part):
        x, y, r, b = label["box"]
        a, c, u, v = part["box"]
        # Require separation on one axis and overlap on the other.
        gap_x, gap_y = max(a - r, x - u), max(c - b, y - v)
        return min(gap_x, gap_y) <= 0 <= max(gap_x, gap_y) <= width * 0.08

    targets = defaultdict(set)
    for label in labels:
        if label.get("title") or label["kind"] != "text" or label["start_sample"] is None:
            continue
        name = label["text"].casefold()
        spoken = [
            i
            for i, beat in enumerate(beats)
            if any(name == entry["text"].casefold() for entry in beat.get("labels", []))
            and contains_name(beat["phrase"], name)
        ]
        if len(spoken) != 1:
            continue
        neighbors = [p for p in parts if close(label, p)]
        if neighbors:
            # A nearby sliver of the background must not take the cue of
            # the colored object explicitly identified by the director.
            if label.get("text_source") == "layout":
                terms = _tokens(beats[spoken[0]]["drawing"].split(" with ")[0])
                neighbors = [p for p in neighbors if _colors(p["rgb"]) & terms] or neighbors
            targets[nearby(label, neighbors)].add(spoken[0])
    return {k: next(iter(v)) for k, v in targets.items() if len(v) == 1}


def _placement(text, center):
    """Score the absolute position, not the anchor being described.

    In "upper left, near the right edge of the leaf" the first two words
    locate the mark. The rest describes its relationship to the leaf.
    """
    head = re.split(r"[,;:]|\b(?:near|beside|anchored|next to)\b", text.casefold(), maxsplit=1)[0]
    tokens = _tokens(head)
    x, y = center
    value = 0.0
    horizontal = _position(head)
    if horizontal is not None and not {"left", "right"} <= tokens:
        value += 1.9 - 5 * abs(x - horizontal)
    above = bool(tokens & {"top", "upper"} or "above the upper" in text.casefold())
    below = bool(tokens & {"bottom", "lower"} or "below the lower" in text.casefold())
    if above != below:
        value += 1.8 - 6 * abs(y - (0.35 if above else 0.8))
    return value


def align_stacked_labels(parts, beats, size):
    """Match vertically separated painted labels to the director's own placement hints."""
    labels = [p for p in parts if p.get("text_source") == "layout" and not p.get("title")]
    if len(labels) < 2:
        return
    planned = [item for beat in beats for item in beat.get("labels", [])]
    positions = {item["text"]: item.get("position", "") for item in planned}
    if (
        len(planned) != len(labels)
        or len(positions) != len(labels)
        or positions.keys() != {p["text"] for p in labels}
    ):
        return
    boxes = sorted((p["box"] for p in labels), key=lambda b: b[1])
    if any(a[3] > b[1] for a, b in pairwise(boxes)):
        return
    width, height = size
    centers = [
        ((x + r) / (2 * width), (y + b) / (2 * height)) for x, y, r, b in (p["box"] for p in labels)
    ]
    scores = np.array([[_placement(positions[p["text"]], c) for c in centers] for p in labels])
    rows, cols = linear_sum_assignment(scores, maximize=True)
    best = scores[rows, cols].sum()
    if best < scores.trace() + 0.75:
        return
    # If blocking any chosen pair leaves an equally good layout, preserve
    # the original interpretation instead of arbitrarily swapping names.
    for i, j in zip(rows, cols, strict=True):
        other = scores.copy()
        other[i, j] = -np.inf
        if other[linear_sum_assignment(other, maximize=True)].sum() > best - 0.25:
            return
    names = [(p["text"], p["start_sample"]) for p in labels]
    for idx, (name, onset) in zip(cols, names, strict=True):
        labels[idx].update(text=name, start_sample=onset)


def _shape_fit(terms, shape, box, width, height):
    """Keep small arrows off large bodies and distinguish long paths from dots."""
    x, y, r, b = box
    w, h = r - x, b - y
    if shape == "line":
        if terms & {"arrow", "ray", "filament", "path", "rod", "string", "axon", "wire"}:
            return 2.2
        if terms & {"circle", "dot", "ball", "disc", "sphere", "square"}:
            return -2.0
    elif shape == "body" and w * h > 0.06 * width * height:
        if terms & {"arrow", "dot", "particle", "tiny"} and not terms & {
            "cell",
            "body",
            "membrane",
            "shape",
            "outline",
            "boundary",
            "broad",
        }:
            return -2.4
        if terms & {"body", "membrane", "soma", "outline", "rectangle", "silhouette"}:
            return 0.9
    return 0.0


def local_assignment(parts, director, palette, size, labels=()):
    """Match color, shape, placement and spoken nouns. Prefer a distinct anchor per beat."""
    width, height = size
    beats = director["beats"]
    layered = director.get("reveal_version", 1) >= 2
    hosts = {p["id"]: host_for(p, parts) for p in parts}
    groups = _groups(parts, hosts, width, height, layered=layered)
    if not groups or not beats:
        raise RunError("Each scene needs at least one drawing and one spoken phrase.")
    targets = _label_targets(labels, parts, beats, width)
    layout = layered and any(p.get("text_source") == "layout" for p in labels)
    # A centered diagram may occupy just the middle third of the canvas.
    # Resolve "left" and "right" within the illustration's actual span.
    boxes = [p["box"] for p in parts if p["box"][2] - p["box"][0] < width * 0.98]
    left = min((x for x, *_ in boxes), default=0)
    right = max((r for _, _, r, _ in boxes), default=width)
    compact = width * 0.2 <= right - left < width * 0.7 and left < width / 2 < right
    scores = np.zeros((len(groups), len(beats)))
    for i, group in enumerate(groups):
        part = max(group, key=lambda p: p["pixels"])
        colors = _colors(part["rgb"])
        if layered and "orange" in colors and max(part["rgb"]) < 200:
            colors.add("brown")
        shape = _shape(part, width, height, layered=layered)
        x, y, r, b = part["box"]
        norms = ((x + r) / (2 * width), (y + b) / (2 * height))
        horizontal = norms[0]
        if compact and left <= x < r <= right:
            horizontal = ((x + r) / 2 - left) / (right - left)
        aliases = _aliases(colors, palette)
        if layered and isinstance(palette, dict):
            # A shared noun such as "cell" does not distinguish opposite
            # sides of a synapse. Keep "sending" and "receiving" instead.
            aliases = {a for a in aliases if sum(a in _tokens(k) for k in palette) == 1}
        introduced = set()
        for j, beat in enumerate(beats):
            drawing = _tokens(beat["drawing"].split(" with ")[0])
            position = _position(beat["position"])
            terms = _tokens(beat["phrase"])
            score = 2.7 if colors & drawing else 1.6 * bool(colors & _tokens(beat["drawing"]))
            score += 3.0 * bool(terms & aliases) + 1.2 * bool(aliases & _tokens(beat["drawing"]))
            if aliases & terms & introduced:
                score -= 1.2  # A recap should rarely own the first sight of an object.
            if layered:
                score += _placement(beat["position"], (horizontal, norms[1]))
                score += _shape_fit(drawing, shape, part["box"], width, height)
                # Match named connectors to the spoken noun rather than a
                # neighboring mark that happens to mention that connector.
                connectors = {"axon", "filament", "wire", "rod", "ray", "string", "shaft"}
                if shape == "line" and ((terms & drawing & connectors) - introduced):
                    score += 2.1
                if shape == "body" and drawing & {"silhouette", "figure", "person"}:
                    score += 1.5
                if shape == "dot" and len(group) >= 3 and "dashed" in drawing:
                    score += 2.5
                    if "arc" in drawing and y > height * 0.55:
                        score += 1.5
            elif position is not None:
                score += 1.6 - 4 * abs(horizontal - position)
            introduced.update(terms)
            if layered and "dotted" in drawing and shape == "dot" and len(group) > 1:
                score += 3.0
            if targets.get(part["id"]) == j and len(group) == 1:
                score += 3.5
            conflicting = drawing & {
                "red",
                "blue",
                "orange",
                "yellow",
                "green",
                "purple",
                "pink",
                "teal",
            } and not colors & _tokens(beat["drawing"])
            if conflicting:
                score -= 1.0
            if shape == "line":
                score += 2.8 * bool(
                    drawing & {"line", "arrow", "connector", "edge", "thin", "fiber"}
                )
            elif shape == "dot":
                score += 2.8 * bool(drawing & {"dot", "tiny", "small", "particle", "point"})
            elif shape == "round":
                score += 1.5 * bool(drawing & {"circle", "ring", "rounded", "disc", "shape"})
            else:
                score += 1.5 * bool(drawing & {"large", "broad", "whole", "big", "main"})
                if part["pixels"] > width * height * 0.05:
                    score += (0.5 if layered else 2.0) * (j == 0)
            if "arrow" in drawing and shape in {"round", "body"}:
                # Separate a small directional mark from the much wider object
                # immediately above or below it, even on a compact diagram.
                thin = (
                    min(r - x, b - y) < max(r - x, b - y) * 0.65
                    and max(r - x, b - y) < width * 0.25
                )
                score += 1.3 if thin else -1.0
            if "line" in drawing and shape != "line":
                score -= 1.2
            if "arrow" in drawing and shape == "line" and colors & drawing:
                score += 1.7
            if shape == "body" and "rounded" in drawing and max(r - x, b - y) < width * 0.18:
                score += 3.5 * bool(colors & drawing)
            # Reading order is a tie breaker, never an instruction to draw
            # an invented object just to have one drawing for every sentence.
            scores[i, j] = score - abs(norms[0] - (j + 0.5) / len(beats))
    chosen = scores.argmax(axis=1)
    # Keep strong visual anchors when the director repeats a drawing or when
    # a recap has no independent ink. Only settle close calls across phrases.
    loss = scores.max(axis=1, keepdims=True) - scores
    for i, j in zip(*linear_sum_assignment(loss), strict=True):
        if loss[i, j] <= (1.1 if layered else 0.35):
            chosen[i] = j
    if layered:
        # A tiny inset may win the first phrase, only to move back to its
        # host during grouping. Open with a visible supporting stroke.
        mass = np.array([sum(p["pixels"] for p in g) for g in groups])
        substantial = mass >= mass.sum() * 0.01
        if not np.any((chosen == 0) & substantial):
            eligible = [i for i, g in enumerate(groups) if substantial[i] and not hosts[g[0]["id"]]]
            if eligible:
                chosen[min(eligible, key=lambda i: loss[i, 0])] = 0
    if not np.any(chosen == 0):
        chosen[np.argmin(loss[:, 0])] = 0
    mapped = {p["id"]: int(j) for g, j in zip(groups, chosen, strict=True) for p in g}
    for part in sorted(parts, key=lambda a: -a["pixels"]):
        parent = hosts[part["id"]]
        if not parent:
            continue
        child = part["id"]
        base = parent["id"]
        if layout and mapped[base] > mapped[child]:
            parent_colors = _colors(parent["rgb"])
            child_colors = _colors(part["rgb"])
            if _shape(parent, width, height) == "line" and "black" in parent_colors & child_colors:
                # A tall outlined figure can be mistaken for a line. Do not
                # leave its eyes and mouth floating before the outline.
                x, y, r, b = parent["box"]
                if (
                    min(r - x, b - y) > width * 0.08
                    and sum(h is parent for h in hosts.values()) >= 2
                ):
                    mapped[base] = mapped[child]
            elif part["box"][1] <= parent["box"][1] + 2 and not parent_colors & child_colors:
                # An object resting on the top edge of a later, differently
                # colored object can stand alone, unlike an interior inset.
                parent_ink = _tokens(beats[mapped[base]]["drawing"].split(" with ")[0])
                child_ink = _tokens(beats[mapped[child]]["drawing"].split(" with ")[0])
                if parent_colors & parent_ink and child_colors & child_ink:
                    continue
        # Floating insets need their supporting drawing first. A single inset
        # using the parent's color (e.g. shading) has no separate spoken cue.
        if (
            mapped[base] > mapped[child]
            and _shape(parent, width, height, layered=layered) == "body"
        ):
            # A neutral sliver of the outline is not an independent arrow.
            if layered and child not in targets and _colors(parent["rgb"]) == _colors(part["rgb"]):
                mapped[child] = mapped[base]
            else:
                mapped[base] = mapped[child]
        if _colors(parent["rgb"]) == _colors(part["rgb"]):
            peers = [
                p
                for p in parts
                if p is not part
                and _colors(part["rgb"]) & _colors(p["rgb"])
                and hosts[p["id"]] is parent
            ]
            if not peers:
                mapped[child] = mapped[base]
    # Edge fragments of the same saturated object stay together.
    # A separate arrow next to an outline is not a fragment of that outline.
    for part in parts:
        if part["pixels"] > 4000:
            continue
        x, y, r, b = part["box"]
        if min(r - x, b - y) < max(r - x, b - y) * 0.65 and "arrow" in _tokens(
            beats[mapped[part["id"]]]["drawing"]
        ):
            continue
        for other in parts:
            if other["pixels"] <= part["pixels"] or other["pixels"] > 4000:
                continue
            a, c, u, v = other["box"]
            if (
                max(x - u, a - r, y - v, c - b) <= 6
                and np.linalg.norm(np.subtract(part["rgb"], other["rgb"])) < 22
            ):
                mapped[part["id"]] = mapped[other["id"]]
                break
    if layered:
        # A fan of offshoots belongs to its trunk unless a later cue
        # explicitly explains the other branches. Do not scatter them
        # across beats based on arbitrary color or reading-order ties.
        branches = [p for p in parts if "branch_of" in p]
        for part in branches:
            base = mapped[part["branch_of"]]
            mapped[part["id"]] = next(
                (
                    i
                    for i, beat in enumerate(beats)
                    if i >= base
                    and re.search(
                        r"\b(?:branches|dendrites|twigs|roots|offshoots)\b", beat["drawing"], re.I
                    )
                ),
                base,
            )
        if branches:
            for pid, host in hosts.items():
                if host and "branch_of" in host:
                    mapped[pid] = max(mapped[pid], mapped[host["id"]])
    return {k: beats[j]["id"] for k, j in mapped.items()}


def apply_review(mapping, review, signature, beats):
    """Reject displaced manual annotations after any pixel, cue or geometry change."""
    if review is None:
        return mapping
    if not isinstance(review, dict) or review.get("signature") != signature:
        raise RunError("The reviewed drawing map does not match these scene inputs.")
    selected = review.get("assignment")
    if (
        not isinstance(selected, dict)
        or selected.keys() != mapping.keys()
        or any(v not in beats for v in selected.values())
    ):
        raise RunError("The reviewed drawing map must assign every graphic to a spoken beat.")
    anchors = review.get("anchors", {})
    if not isinstance(anchors, dict) or any(
        k not in mapping or not isinstance(v, str) or not v.strip() for k, v in anchors.items()
    ):
        raise RunError("Expected word anchors for known graphics.")
    return selected
