"""Skeleton graph tracing for stroke animation.

Decomposes a stroke's skeleton into paths between endpoints/junctions and
orders them into sequential pen strokes, so multi-branch line art (an X, a
plus, an arrow with its head, grids, wheels) draws one path after another
the way a hand would, instead of BFS growing every branch at once.
"""

from collections import deque

import cv2
import numpy as np
from scipy import ndimage

# A bit for each neighbor, in the original row-major traversal order.
# Each occupied pixel can then follow its links without scanning a 3x3
# neighborhood in Python on every step.
_NEIGHBOR_BITS = np.array([[1, 2, 4], [8, 0, 16], [32, 64, 128]], dtype=np.uint8)
_NEIGHBORS = tuple(
    tuple((y - 1, x - 1) for y in range(3) for x in range(3) if code & int(_NEIGHBOR_BITS[y, x]))
    for code in range(256)
)
_DEGREES = np.array([len(links) for links in _NEIGHBORS], dtype=np.int16)


def _neighbor_codes(skeleton: np.ndarray) -> np.ndarray:
    return cv2.filter2D(
        skeleton.astype(np.uint8), -1, _NEIGHBOR_BITS, borderType=cv2.BORDER_CONSTANT
    )


def skeleton_degree(skeleton: np.ndarray) -> np.ndarray:
    return cv2.LUT(_neighbor_codes(skeleton), _DEGREES)


def bfs_skeleton(skeleton, start):
    """BFS along skeleton pixels using a deque.

    O(skeleton_length) instead of O(diameter × crop_area) for the
    old iterative-dilation approach.
    """
    h, w = skeleton.shape
    dists = np.full((h, w), np.inf, dtype=np.float32)
    sy, sx = start
    if sy < 0 or sy >= h or sx < 0 or sx >= w or not skeleton[sy, sx]:
        return dists

    codes = _neighbor_codes(skeleton)
    dists[sy, sx] = 0.0
    q = deque([(sy, sx)])

    while q:
        y, x = q.popleft()
        nd = dists[y, x] + 1.0
        for dy, dx in _NEIGHBORS[codes[y, x]]:
            ny, nx = y + dy, x + dx
            if dists[ny, nx] == np.inf:
                dists[ny, nx] = nd
                q.append((ny, nx))
    return dists


def unique_coords(coords: np.ndarray) -> np.ndarray:
    if len(coords) == 0:
        return coords.reshape(0, 2).astype(np.int32)
    coords = coords.astype(np.int32)
    keys = (coords[:, 0].astype(np.int64) << 32) | coords[:, 1].astype(np.int64)
    _, idx = np.unique(keys, return_index=True)
    return coords[np.sort(idx)]


def stroke_progress(stroke: dict, coords: np.ndarray) -> np.ndarray:
    values = stroke["rank"].astype(np.float32)

    span = float(values.max() - values.min()) if len(values) else 0.0
    if span <= 1e-6:
        return np.zeros(len(coords), dtype=np.float32)
    return ((values - values.min()) / span).astype(np.float32)


def oriented_core(path: dict, from_start: bool) -> np.ndarray:
    """Return path pixels ordered away from the selected junction side."""
    coords = np.asarray(path.get("core", path["coords"]), dtype=np.int32)
    if coords.ndim != 2 or coords.shape[1] != 2:
        coords = np.asarray(path["coords"], dtype=np.int32).reshape(-1, 2)
    return coords if from_start else coords[::-1]


def outward_direction(path: dict, from_start: bool) -> np.ndarray:
    """Unit tangent pointing from a junction into a path."""
    coords = oriented_core(path, from_start)
    if len(coords) < 2:
        return np.zeros(2, dtype=np.float32)
    lookahead = min(5, len(coords) - 1)
    direction = coords[lookahead].astype(np.float32) - coords[0].astype(np.float32)
    norm = float(np.linalg.norm(direction))
    if norm <= 1e-6:
        return np.zeros(2, dtype=np.float32)
    return direction / norm


def pair_junction_branches(paths: list) -> dict:
    """Pair incident path ends into the straightest continuations.

    Skeleton extraction cuts every line at a junction. Pairing the most
    opposite outward tangents reconstructs the original pen strokes: the top
    and bottom arms of a plus become one stroke, as do its left and right
    arms. Unpaired arms become separate pen strokes.
    """
    incident: dict[int, list[tuple[int, bool]]] = {}
    for index, path in enumerate(paths):
        start_node = path.get("start_node")
        end_node = path.get("end_node")
        if start_node is not None:
            incident.setdefault(start_node, []).append((index, True))
        if end_node is not None:
            incident.setdefault(end_node, []).append((index, False))

    pairings = {}
    for tokens in incident.values():
        if len(tokens) < 2:
            continue
        directions = [outward_direction(paths[i], start) for i, start in tokens]
        available = set(tokens)
        candidates = []
        for left_index in range(len(tokens)):
            left = tokens[left_index]
            left_direction = directions[left_index]
            if not left_direction.any():
                continue
            for right_index in range(left_index + 1, len(tokens)):
                right = tokens[right_index]
                if left[0] == right[0]:
                    continue
                right_direction = directions[right_index]
                if not right_direction.any():
                    continue
                # Opposite outward tangents form the straightest continuous
                # stroke through the junction, so lower cosine is better.
                cosine = float(np.dot(left_direction, right_direction))
                candidates.append((cosine, left, right))

        for _cosine, left, right in sorted(candidates, key=lambda item: item[0]):
            if left not in available or right not in available:
                continue
            pairings[left] = right
            pairings[right] = left
            available.remove(left)
            available.remove(right)

    return pairings


def build_line_art_strokes(paths: list, skel_crop: np.ndarray) -> list:
    del skel_crop  # Kept in the signature for animator/test compatibility.
    paths = [path for path in paths if len(path["coords"]) >= 2]
    if not paths:
        return []

    pairings = pair_junction_branches(paths)
    used_paths = set()
    strokes = []

    def token_position(token: tuple[int, bool]) -> tuple:
        path_index, from_start = token
        path = paths[path_index]
        point = path["start"] if from_start else path["end"]
        endpoint = path.get("start_is_endpoint") if from_start else path.get("end_is_endpoint")
        return (0 if endpoint else 1, float(point[0]), float(point[1]))

    def append_trail(first_token: tuple[int, bool]) -> None:
        trail = []
        token = first_token
        while token is not None:
            path_index, from_start = token
            if path_index in used_paths:
                break
            path = paths[path_index]
            if path.get("start_node") is None and path.get("end_node") is None:
                # A closed path has no endpoint tangent to pair. Preserve one
                # stable contour front beginning at its top-left pixel.
                coords = np.asarray(path["coords"], dtype=np.int32)
                first = min(
                    range(len(coords)),
                    key=lambda index: (
                        int(coords[index, 0]),
                        int(coords[index, 1]),
                    ),
                )
                coords = np.roll(coords, -first, axis=0)
            else:
                coords = oriented_core(path, from_start)
            if len(coords):
                trail.append(coords)
            used_paths.add(path_index)

            exit_token = (path_index, not from_start)
            token = pairings.get(exit_token)

        if not trail:
            return
        coords = unique_coords(np.concatenate(trail, axis=0))
        if len(coords) < 2:
            return
        strokes.append(
            {
                "coords": coords,
                "rank": np.arange(len(coords), dtype=np.float32),
                "weight": len(coords),
            }
        )

    # Begin at natural or unpaired ends. Following the precomputed junction
    # pairings then produces complete endpoint-to-endpoint pen strokes.
    start_tokens = []
    for index, path in enumerate(paths):
        for from_start, node_key in ((True, "start_node"), (False, "end_node")):
            token = (index, from_start)
            if path.get(node_key) is None or token not in pairings:
                start_tokens.append(token)
    for token in sorted(start_tokens, key=token_position):
        append_trail(token)

    # Closed graphs can have every end paired. Start any remaining trail from
    # its stable top-left side and follow the same continuity map.
    while len(used_paths) < len(paths):
        choices = []
        for index in range(len(paths)):
            if index in used_paths:
                continue
            choices.extend(((index, True), (index, False)))
        append_trail(min(choices, key=token_position))

    return strokes


def extract_skeleton_paths(skeleton: np.ndarray) -> list:
    codes = _neighbor_codes(skeleton)
    degree = cv2.LUT(codes, _DEGREES)
    node_mask = skeleton & (degree != 2)
    labeled_nodes, n_nodes = ndimage.label(node_mask.astype(np.uint8))

    if n_nodes == 0:
        return extract_cycle_paths(skeleton)

    node_pixels = {}
    node_centers = {}
    endpoints = set()
    node_objects = ndimage.find_objects(labeled_nodes)
    for node_id, sl in enumerate(node_objects, 1):
        if sl is None:
            continue
        ys_local, xs_local = np.where(labeled_nodes[sl] == node_id)
        if len(ys_local) == 0:
            continue
        ys = ys_local + sl[0].start
        xs = xs_local + sl[1].start
        pts = np.column_stack((ys, xs)).astype(np.int32)
        node_pixels[node_id] = pts
        node_centers[node_id] = (float(ys.mean()), float(xs.mean()))
        degrees = degree[ys, xs]
        if np.any(degrees == 1) and not np.any(degrees >= 3):
            endpoints.add(node_id)

    visited = np.zeros(skeleton.shape, dtype=bool)
    paths = []
    for node_id, pts in node_pixels.items():
        for py, px in pts.tolist():
            for dy, dx in _NEIGHBORS[codes[py, px]]:
                ny, nx = py + dy, px + dx
                if node_mask[ny, nx] or visited[ny, nx]:
                    continue
                path = walk_skeleton_path(
                    codes,
                    node_mask,
                    labeled_nodes,
                    visited,
                    node_id,
                    (py, px),
                    (ny, nx),
                )
                if path:
                    append_skeleton_path(
                        paths,
                        path,
                        node_pixels,
                        node_centers,
                        endpoints,
                    )

    if not paths:
        return extract_cycle_paths(skeleton)
    return paths


def walk_skeleton_path(
    codes: np.ndarray,
    node_mask: np.ndarray,
    labeled_nodes: np.ndarray,
    visited: np.ndarray,
    start_node: int,
    prev: tuple[int, int],
    curr: tuple[int, int],
) -> dict | None:
    core = []
    end_node = None
    while True:
        y, x = curr
        if node_mask[y, x]:
            end_node = int(labeled_nodes[y, x])
            break
        if visited[y, x]:
            break

        visited[y, x] = True
        core.append((y, x))
        # A non-node has exactly two links, one back to the previous
        # pixel and one forward to a new pixel, node, or visited point.
        (dy, dx), (dy2, dx2) = _NEIGHBORS[codes[y, x]]
        first = (y + dy, x + dx)
        prev, curr = curr, (y + dy2, x + dx2) if first == prev else first

    if len(core) < 2:
        return None
    return {
        "start_node": start_node,
        "end_node": end_node,
        "core": np.array(core, dtype=np.int32),
    }


def append_skeleton_path(
    paths: list,
    path: dict,
    node_pixels: dict,
    node_centers: dict,
    endpoints: set[int],
):
    start_node = path["start_node"]
    end_node = path["end_node"]
    pieces = [node_pixels[start_node], path["core"]]
    start = node_centers[start_node]
    end = (
        node_centers[end_node]
        if end_node in node_centers
        else tuple(path["core"][-1].astype(float))
    )
    # The walk visits each non-node once. Only a loop back to its
    # starting node can repeat coordinates in these disjoint pieces.
    if end_node in node_pixels and end_node != start_node:
        pieces.append(node_pixels[end_node])

    coords = np.concatenate(pieces, axis=0)
    paths.append(
        {
            "coords": coords,
            "core": path["core"],
            "start_node": start_node,
            "end_node": end_node,
            "start": start,
            "end": end,
            "top": int(coords[:, 0].min()),
            "left": int(coords[:, 1].min()),
            "start_is_endpoint": start_node in endpoints,
            "end_is_endpoint": end_node in endpoints,
        }
    )


def extract_cycle_paths(skeleton: np.ndarray) -> list:
    contours, _ = cv2.findContours(
        skeleton.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE
    )
    paths = []
    for contour in contours:
        coords_xy = contour.reshape(-1, 2)
        if len(coords_xy) < 4:
            continue
        coords = np.column_stack((coords_xy[:, 1], coords_xy[:, 0])).astype(np.int32)
        coords = unique_coords(coords)
        paths.append(
            {
                "coords": coords,
                "core": coords,
                "start": tuple(coords[0].astype(float)),
                "end": tuple(coords[-1].astype(float)),
                "top": int(coords[:, 0].min()),
                "left": int(coords[:, 1].min()),
            }
        )
    return paths
