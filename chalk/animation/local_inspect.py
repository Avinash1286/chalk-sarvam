from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image
from scipy import ndimage

from . import pixel_cache
from .annotation import inspect_ownership
from .image_scene import BACKGROUND_THRESHOLD, ImageSceneError, ImageSceneRenderer, darkest_channel

CORE_INK_THRESHOLD = 235


def _box_edge_gap(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> float:
    """Return Euclidean edge-to-edge distance between two normalized (x1, y1, x2, y2) boxes."""
    dx = max(a[0] - b[2], 0.0, b[0] - a[2])
    dy = max(a[1] - b[3], 0.0, b[1] - a[3])
    return math.hypot(dx, dy)


def _nearby_owner(owners, x, y, radius=10):
    """An isolated speck only needs the nearest stable stroke within its snap radius."""
    left, top = max(0, x - radius), max(0, y - radius)
    patch = owners[top : y + radius + 1, left : x + radius + 1]
    # SciPy's 2D Euclidean transform breaks exact ties by x, then y.
    cols, rows = np.nonzero(patch.T)
    if not cols.size:
        return 0
    dist_sq = (cols + left - x) ** 2 + (rows + top - y) ** 2
    best = int(dist_sq.argmin())
    return int(patch[rows[best], cols[best]]) if dist_sq[best] <= radius**2 else 0


def _extend_fringe(owners, strong, dilation):
    """Use the exact nearest stroke and a closed integer disk for its fringe."""
    empty = owners == 0
    nearest = ndimage.distance_transform_edt(empty, return_indices=True, return_distances=False)
    # Disk membership is exactly distance <= dilation. Avoid allocating a
    # second pair of full-resolution float coordinate planes for distances.
    y, x = np.ogrid[-dilation : dilation + 1, -dilation : dilation + 1]
    disk = (x * x + y * y <= dilation * dilation).astype(np.uint8)
    near = cv2.dilate((~empty).view(np.uint8), disk).view(bool)
    fill = empty & (strong | near)
    owners[fill] = owners[nearest[0][fill], nearest[1][fill]]
    return nearest


def _box_overlap_and_dist(
    comp_norm: tuple[float, float, float, float], target: dict
) -> tuple[float, float]:
    """Return (intersection_over_comp_area, normalized_center_to_box_distance)."""
    cx1, cy1, cx2, cy2 = comp_norm
    tx1, ty1 = float(target["x"]), float(target["y"])
    tx2, ty2 = tx1 + float(target["width"]), ty1 + float(target["height"])
    ix1, iy1 = max(cx1, tx1), max(cy1, ty1)
    ix2, iy2 = min(cx2, tx2), min(cy2, ty2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    comp_area = max(1e-6, (cx2 - cx1) * (cy2 - cy1))
    overlap = inter / comp_area
    # Distance from component center to nearest point on target box.
    mx, my = (cx1 + cx2) / 2.0, (cy1 + cy2) / 2.0
    dx = max(tx1 - mx, 0.0, mx - tx2)
    dy = max(ty1 - my, 0.0, my - ty2)
    return overlap, math.hypot(dx, dy)


@dataclass
class LocalInspectionResult:
    passed: bool
    regions: list[dict] | None = None
    blockers: list[dict] = field(default_factory=list)
    heading_error: str | None = None
    reason: str = ""
    ocr_available: bool = False
    has_contacts: bool = False
    metrics: dict = field(default_factory=dict)
    # Only valid for the unchanged source, mask files and output size in this invocation.
    verified: tuple[ImageSceneRenderer, dict] | None = field(
        default=None, repr=False, compare=False
    )


def _parse_hex_rgb(hex_color: str) -> tuple[float, float, float] | None:
    """Parse '#RRGGBB' or '#RGB' into (r, g, b) floats in 0..255, or None if invalid."""
    raw = hex_color.strip().lstrip("#")
    if len(raw) == 3 and all(c in "0123456789abcdefABCDEF" for c in raw):
        raw = "".join(c * 2 for c in raw)
    if len(raw) != 6 or not all(c in "0123456789abcdefABCDEF" for c in raw):
        return None
    return (float(int(raw[0:2], 16)), float(int(raw[2:4], 16)), float(int(raw[4:6], 16)))


def _is_gray_filled_shape(pix: np.ndarray, cw: int, ch: int, width: int, height: int) -> bool:
    """Return True when a neutral component is a light/mid-gray filled graphic (e.g. #D6DBE2 tile/circle)
    with a dark outline rather than a solid black text glyph."""
    min_dim = max(14, round(min(width, height) * 0.018))
    if cw < min_dim or ch < min_dim:
        return False
    pix_luma = pix.astype(np.float32).mean(axis=1)
    gray_fill_frac = float((pix_luma >= 155.0).mean())
    dark_ink_frac = float((pix_luma < 100.0).mean())
    return gray_fill_frac >= 0.30 and dark_ink_frac <= 0.58


def _detect_text_lines_cv(
    rgb: np.ndarray,
    labels: np.ndarray,
    stats: np.ndarray,
    num_labels: int,
) -> list[dict]:
    """Detect candidate neutral-black horizontal text clusters purely via OpenCV (0 OCR)."""
    height, width = rgb.shape[:2]
    glyphs: list[dict] = []
    for cid in range(1, num_labels):
        cx, cy, cw, ch, area = (int(v) for v in stats[cid])
        # Allow tall title glyphs (up to 16% canvas height) in the top title band and bold
        # bottom takeaways (up to 9.5% canvas height) in the body. Reject tall sparse vertical,
        # wide horizontal, and diagonal pointer arrows while preserving solid capital 'I'/'1'/'!'
        # glyphs (fill ratio ~0.75-0.95) and touching uppercase letters (fill ratio ~0.58-0.75).
        in_title_band = (cy + ch / 2.0) < height * 0.22
        max_glyph_h = height * (0.16 if in_title_band else 0.095)
        if area < 6 or ch > max_glyph_h or cw > width * 0.14 or area > width * height * 0.014:
            continue
        bbox_area = max(1, cw * ch)
        fill_ratio = area / bbox_area
        if not in_title_band and ch > height * 0.065 and ch > cw * 1.8 and fill_ratio < 0.40:
            continue
        if not in_title_band and cw > width * 0.045 and cw > ch * 1.6 and fill_ratio < 0.44:
            continue
        if not in_title_band and cw > width * 0.028 and ch > height * 0.055 and fill_ratio < 0.34:
            continue
        comp_mask = labels[cy : cy + ch, cx : cx + cw] == cid
        pix = rgb[cy : cy + ch, cx : cx + cw][comp_mask]
        chroma = float((pix.max(axis=1).astype(np.int16) - pix.min(axis=1).astype(np.int16)).mean())
        luma = float(pix.mean())
        if chroma > 32.0 or luma > 155.0:
            continue
        if _is_gray_filled_shape(pix, cw, ch, width, height):
            continue
        if cw > 45 and ch > 45 and fill_ratio < 0.22:
            continue
        glyphs.append(
            {
                "cid": cid,
                "x1": cx,
                "y1": cy,
                "x2": cx + cw,
                "y2": cy + ch,
                "w": cw,
                "h": ch,
                "area": area,
                "cy": cy + ch / 2.0,
                "cx": cx + cw / 2.0,
            }
        )
    if not glyphs:
        return []

    glyphs.sort(key=lambda g: g["x1"])
    n = len(glyphs)
    parent = list(range(n))

    def _find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def _union(a: int, b: int) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            parent[rb] = ra

    for i in range(n):
        gi = glyphs[i]
        for j in range(i + 1, n):
            gj = glyphs[j]
            mh = max(gi["h"], gj["h"], 14)
            if gj["x1"] - gi["x2"] > mh * 2.0:
                break
            v_ov = min(gi["y2"], gj["y2"]) - max(gi["y1"], gj["y1"])
            v_gap = max(0, max(gi["y1"] - gj["y2"], gj["y1"] - gi["y2"]))
            h_gap = max(0, gj["x1"] - gi["x2"])
            h_ov = min(gi["x2"], gj["x2"]) - max(gi["x1"], gj["x1"])
            same_row = v_ov >= min(gi["h"], gj["h"]) * 0.30 or abs(gi["cy"] - gj["cy"]) <= mh * 0.30
            # Restrict vertical stacking strictly to small diacritics (i/j dot) or '=' bars so
            # two distinct full-size text rows never fuse into one cluster.
            stacked = (
                h_ov > -4
                and v_gap <= mh * 0.40
                and min(gi["h"], gj["h"]) <= mh * 0.42
                and min(gi["w"], gj["w"]) <= mh * 0.65
            )
            # Keep horizontal clustering tight enough (<=0.85*mh) that separate adjacent same-row
            # labels never fuse prematurely; _assign_texts_cv() Step 3 safely absorbs wider spaces
            # belonging to the same label while respecting neighboring labels.
            if same_row and h_gap <= mh * 0.85:
                if min(gi["h"], gj["h"]) >= mh * 0.35 or min(gi["w"], gj["w"]) <= mh * 0.50:
                    _union(i, j)
            elif stacked:
                _union(i, j)

    groups: dict[int, list[dict]] = {}
    for i, g in enumerate(glyphs):
        groups.setdefault(_find(i), []).append(g)

    lines: list[dict] = []
    for ms in groups.values():
        ms_sorted = sorted(ms, key=lambda m: m["x1"])
        x1 = min(m["x1"] for m in ms_sorted)
        y1 = min(m["y1"] for m in ms_sorted)
        x2 = max(m["x2"] for m in ms_sorted)
        y2 = max(m["y2"] for m in ms_sorted)
        lw, lh = x2 - x1, y2 - y1
        # Filter single long straight strokes (arrow shafts, axes, divider bars).
        if len(ms_sorted) == 1 and max(lw, lh) > 35 and (max(lw, lh) / max(1, min(lw, lh))) > 3.2:
            continue
        lines.append(
            {
                "px": (x1, y1, x2, y2),
                "norm": (
                    x1 / width * 1000.0,
                    y1 / height * 1000.0,
                    x2 / width * 1000.0,
                    y2 / height * 1000.0,
                ),
                "cids": [m["cid"] for m in ms_sorted],
                "glyphs": ms_sorted,
                "count": len(ms_sorted),
                "area": sum(m["area"] for m in ms_sorted),
                "cx": (x1 + x2) / 2.0 / width * 1000.0,
                "cy": (y1 + y2) / 2.0 / height * 1000.0,
                "nw": lw / width * 1000.0,
                "nh": lh / height * 1000.0,
            }
        )
    return lines


def _make_cv_line(ms: list[dict], width: float, height: float) -> dict:
    ms_sorted = sorted(ms, key=lambda m: m["x1"])
    x1 = min(m["x1"] for m in ms_sorted)
    y1 = min(m["y1"] for m in ms_sorted)
    x2 = max(m["x2"] for m in ms_sorted)
    y2 = max(m["y2"] for m in ms_sorted)
    lw, lh = x2 - x1, y2 - y1
    return {
        "px": (x1, y1, x2, y2),
        "norm": (
            x1 / width * 1000.0,
            y1 / height * 1000.0,
            x2 / width * 1000.0,
            y2 / height * 1000.0,
        ),
        "cids": [m["cid"] for m in ms_sorted],
        "glyphs": ms_sorted,
        "count": len(ms_sorted),
        "area": sum(m["area"] for m in ms_sorted),
        "cx": (x1 + x2) / 2.0 / width * 1000.0,
        "cy": (y1 + y2) / 2.0 / height * 1000.0,
        "nw": lw / width * 1000.0,
        "nh": lh / height * 1000.0,
    }


def _assign_texts_cv(
    lines: list[dict],
    texts: list[dict],
    graphics: list[dict],
) -> dict[str, list[int]] | None:
    """Match pure-CV text clusters 1-to-1 to standalone design texts (no OCR required)."""
    from scipy.optimize import linear_sum_assignment

    if not texts:
        return {}
    if not lines:
        return None

    assigned: dict[str, list[int]] = {}
    used: set[int] = set()

    # 1. Anchor the top heading line first (always the topmost horizontal text cluster).
    title_t = next((t for t in texts if t.get("relative_size") == "title"), None)
    if title_t is not None:
        tb = title_t["bounds"]
        title_clen = max(1, len(title_t["text"].replace(" ", "")))
        max_title_y = max(230.0, float(tb["y"]) + float(tb["height"]) + 110.0)
        cands = [
            i
            for i, ln in enumerate(lines)
            if ln["norm"][1] < max_title_y and ln["count"] >= min(2, title_clen)
        ]
        if not cands:
            cands = [i for i, ln in enumerate(lines) if ln["norm"][1] < max_title_y + 40.0]
        if not cands:
            return None
        best_y = min(lines[i]["cy"] for i in cands)
        # Include all clusters on the same heading baseline (including 1-char words like
        # '1', 'A', 'I', or 'S' in titles such as 'THE WALL AT S = 1').
        title_idxs = [i for i in range(len(lines)) if abs(lines[i]["cy"] - best_y) <= 45.0]
        assigned[title_t["id"]] = title_idxs
        used.update(title_idxs)

    rem_t = [t for t in texts if t["id"] not in assigned]
    rem_l = [i for i in range(len(lines)) if i not in used]
    if not rem_t:
        return assigned

    # If two adjacent same-row planned labels accidentally fused into one wide CV cluster
    # (e.g. '1,000 PIECES' + 'HOURS TO SOLVE' with a tight gutter), split the cluster at its
    # widest internal horizontal glyph gap near the proportional boundary between the two labels.
    if rem_l and any(ln.get("glyphs") for ln in lines):
        split_changed = True
        while split_changed:
            split_changed = False
            for li_pos, idx in enumerate(list(rem_l)):
                ln = lines[idx]
                gs = ln.get("glyphs")
                if not gs or len(gs) < 6:
                    continue
                lx1, ly1, lx2, ly2 = ln["norm"]
                # Find distinct planned non-title labels horizontally spanned by this cluster.
                spanned = []
                for t in rem_t:
                    tb = t["bounds"]
                    tcx = float(tb["x"]) + float(tb["width"]) / 2.0
                    tcy = float(tb["y"]) + float(tb["height"]) / 2.0
                    if lx1 - 30.0 <= tcx <= lx2 + 30.0 and abs(ln["cy"] - tcy) <= 185.0:
                        spanned.append((tcx, t))
                if len(spanned) < 2:
                    continue
                spanned.sort(key=lambda item: item[0])
                # Pick adjacent planned pair on roughly the same row.
                pair = None
                for k in range(len(spanned) - 1):
                    _, ta = spanned[k]
                    _, tb = spanned[k + 1]
                    acy = float(ta["bounds"]["y"]) + float(ta["bounds"]["height"]) / 2.0
                    bcy = float(tb["bounds"]["y"]) + float(tb["bounds"]["height"]) / 2.0
                    if abs(acy - bcy) <= 95.0:
                        clen_a = max(1, len(ta["text"].replace(" ", "")))
                        clen_b = max(1, len(tb["text"].replace(" ", "")))
                        max_plan_w = max(float(ta["bounds"]["width"]), float(tb["bounds"]["width"]))
                        if len(gs) >= round((clen_a + clen_b) * 0.72) and (
                            len(rem_l) < len(rem_t) or ln["nw"] > max_plan_w * 1.45
                        ):
                            pair = (ta, tb, clen_a, clen_b)
                            break
                if pair is None:
                    continue
                ta, tb, clen_a, clen_b = pair
                # Recover canvas px dimensions from norm/px ratio.
                pw = (ln["px"][2] - ln["px"][0]) / max(1e-6, ln["nw"] / 1000.0)
                ph = (ln["px"][3] - ln["px"][1]) / max(1e-6, ln["nh"] / 1000.0)
                med_h = float(np.median([g["h"] for g in gs]))
                target_frac = clen_a / max(1, clen_a + clen_b)
                target_x = ln["px"][0] + (ln["px"][2] - ln["px"][0]) * target_frac
                best_split = None
                best_score = -1e9
                for k in range(1, len(gs)):
                    left_max_x = max(g["x2"] for g in gs[:k])
                    right_min_x = min(g["x1"] for g in gs[k:])
                    gap = right_min_x - left_max_x
                    if gap < med_h * 0.42:
                        continue
                    mid_x = (left_max_x + right_min_x) / 2.0
                    pos_pen = abs(mid_x - target_x) / max(1.0, ln["px"][2] - ln["px"][0])
                    if pos_pen > 0.28:
                        continue
                    score = gap - pos_pen * med_h * 2.5
                    if score > best_score:
                        best_score = score
                        best_split = k
                if best_split is not None:
                    left_ln = _make_cv_line(gs[:best_split], pw, ph)
                    right_ln = _make_cv_line(gs[best_split:], pw, ph)
                    lines[idx] = left_ln
                    new_idx = len(lines)
                    lines.append(right_ln)
                    rem_l.insert(li_pos + 1, new_idx)
                    split_changed = True
                    break

    if len(rem_l) < len(rem_t):
        return None

    # Exclude 1-component clusters sitting squarely inside a connector/arrow graphic box unless
    # a 1-2 char label explicitly sits even closer (prevents stealing short black arrows!).
    arrow_boxes = [
        g["bounds"]
        for g in graphics
        if g.get("kind") in {"arrow", "leader_line"}
        or bool(str(g.get("arrow_route") or "").strip())
    ]

    cost = np.full((len(rem_t), len(rem_l)), 1e6, dtype=np.float64)
    for ti, t in enumerate(rem_t):
        tb = t["bounds"]
        tcx = float(tb["x"]) + float(tb["width"]) / 2.0
        tcy = float(tb["y"]) + float(tb["height"]) / 2.0
        clen = max(1, len(t["text"].replace(" ", "")))
        for li, idx in enumerate(rem_l):
            ln = lines[idx]
            ov, dist = _box_overlap_and_dist(ln["norm"], tb)
            cdist = math.hypot(ln["cx"] - tcx, (ln["cy"] - tcy) * 1.4)
            c_ratio = max(ln["count"], clen) / max(1, min(ln["count"], clen))
            len_pen = abs(ln["count"] - clen) * 8.0 + (c_ratio - 1.0) * 50.0
            if clen <= 2 and ln["count"] >= 4:
                len_pen += 260.0
            if clen == 1 and ln["count"] == 1 and ln["nh"] < 14.0:
                len_pen += 180.0
            # Penalize single-component shapes that overlap an arrow box when a multi-char text isn't expected there.
            if ln["count"] == 1 and arrow_boxes:
                if (
                    any(_box_overlap_and_dist(ln["norm"], ab)[0] >= 0.45 for ab in arrow_boxes)
                    and ov < 0.25
                ):
                    len_pen += 240.0
            cost[ti, li] = dist * 0.7 + cdist * 0.85 - ov * 100.0 + len_pen

    row_ind, col_ind = linear_sum_assignment(cost)
    for ti, li in zip(row_ind, col_ind, strict=False):
        if cost[ti, li] > 550.0:
            return None
        assigned[rem_t[ti]["id"]] = [rem_l[li]]
        used.add(rem_l[li])

    # 2. Enforce clean left-to-right ordering on same-row equal-length short labels (e.g. '0' and '1').
    for i in range(len(rem_t)):
        ta = rem_t[i]
        for j in range(i + 1, len(rem_t)):
            tb_el = rem_t[j]
            if abs(len(ta["text"].replace(" ", "")) - len(tb_el["text"].replace(" ", ""))) > 1:
                continue
            ba, bb = ta["bounds"], tb_el["bounds"]
            acy = float(ba["y"]) + float(ba["height"]) / 2.0
            bcy = float(bb["y"]) + float(bb["height"]) / 2.0
            if abs(acy - bcy) > 55.0:
                continue
            acx = float(ba["x"]) + float(ba["width"]) / 2.0
            bcx = float(bb["x"]) + float(bb["width"]) / 2.0
            if abs(acx - bcx) < 40.0:
                continue
            la = lines[assigned[ta["id"]][0]]
            lb = lines[assigned[tb_el["id"]][0]]
            if abs(la["cy"] - lb["cy"]) <= 55.0 and ((acx < bcx) != (la["cx"] < lb["cx"])):
                assigned[ta["id"]], assigned[tb_el["id"]] = (
                    assigned[tb_el["id"]],
                    assigned[ta["id"]],
                )

    # 3. Iteratively absorb split inline words (wide spaces, '=', spaced digits) & wrapped 2nd lines.
    changed = True
    while changed:
        changed = False
        for idx in [i for i in range(len(lines)) if i not in used]:
            ln = lines[idx]
            if (
                ln["count"] == 1
                and arrow_boxes
                and any(_box_overlap_and_dist(ln["norm"], ab)[0] >= 0.45 for ab in arrow_boxes)
            ):
                continue
            lx1, ly1, lx2, ly2 = ln["norm"]
            best_tid = None
            best_gap = 1e9
            for t in rem_t:
                clen = max(1, len(t["text"].replace(" ", "")))
                cur = assigned[t["id"]]
                cur_cnt = sum(lines[k]["count"] for k in cur)
                if cur_cnt >= clen + 2:
                    continue
                bx1 = min(lines[k]["norm"][0] for k in cur)
                by1 = min(lines[k]["norm"][1] for k in cur)
                bx2 = max(lines[k]["norm"][2] for k in cur)
                by2 = max(lines[k]["norm"][3] for k in cur)
                lh = max(ly2 - ly1, by2 - by1, 18.0)
                v_ov = min(ly2, by2) - max(ly1, by1)
                h_gap = max(0.0, max(lx1 - bx2, bx1 - lx2))
                same_row_inline = (v_ov > -lh * 0.15) and (h_gap <= lh * 2.4)
                if same_row_inline:
                    seg_x1, seg_x2 = min(lx1, bx1), max(lx2, bx2)
                    blocked = False
                    for ot in rem_t:
                        if ot["id"] == t["id"]:
                            continue
                        oc = assigned[ot["id"]]
                        ox1 = min(lines[k]["norm"][0] for k in oc)
                        oy1 = min(lines[k]["norm"][1] for k in oc)
                        ox2 = max(lines[k]["norm"][2] for k in oc)
                        oy2 = max(lines[k]["norm"][3] for k in oc)
                        if (
                            min(oy2, max(ly2, by2)) > max(oy1, min(ly1, by1))
                            and ox1 < seg_x2
                            and ox2 > seg_x1
                        ):
                            blocked = True
                            break
                    if not blocked and h_gap < best_gap:
                        best_gap = h_gap
                        best_tid = t["id"]
                if ln["count"] >= 2:
                    h_ov = min(lx2, bx2) - max(lx1, bx1)
                    v_gap = max(0.0, max(ly1 - by2, by1 - ly2))
                    lh_a, lh_b = max(1.0, ly2 - ly1), max(1.0, by2 - by1)
                    min_lh = min(lh_a, lh_b)
                    # Wrapped 2nd line of a label has similar glyph height and tight line spacing
                    # (prevents distant graphic motion streaks from being swallowed into a label).
                    if (
                        h_ov > 0
                        and v_gap <= min_lh * 0.90
                        and max(lh_a, lh_b) <= min_lh * 1.55
                        and v_gap < best_gap
                    ):
                        best_gap = v_gap
                        best_tid = t["id"]
            if best_tid is not None:
                assigned[best_tid].append(idx)
                used.add(idx)
                changed = True
    return assigned


def _box_contain_frac(
    inner: tuple[float, float, float, float], outer: tuple[float, float, float, float]
) -> float:
    """Return fraction of inner box area contained inside outer box."""
    ix1, iy1 = max(inner[0], outer[0]), max(inner[1], outer[1])
    ix2, iy2 = min(inner[2], outer[2]), min(inner[3], outer[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    area = max(1e-6, (inner[2] - inner[0]) * (inner[3] - inner[1]))
    return inter / area


def _repeated_mark_owners(features, owners, bounds, colors):
    """Keep a repeated mark with its cluster when it spills across a planned edge.

    A single misplaced particle can overlap a larger drawing's *planned* box
    more than its own. Require two neighboring peers with the same dimensions,
    ink area and measured color, plus independent support from both planned
    fills. Never pull an interior detail out of a larger painted outline.
    """
    if len(colors) < 2 or len(features) > 128:
        return {}
    marks = {
        cid: f
        for cid, f in features.items()
        if owners[cid] in colors and f["is_colored"] and f["chrom_rgb"] is not None
    }
    changes = {}
    for cid, mark in marks.items():
        owner = owners[cid]
        box, rgb = mark["norm"], mark["chrom_rgb"]
        if (
            math.dist(rgb, colors[owner]) < 120
            or _box_overlap_and_dist(box, bounds[owner])[0] >= 0.5
        ):
            continue
        if any(
            other["area"] > mark["area"] and _box_contain_frac(box, other["norm"]) > 0.5
            for other in features.values()
        ):
            continue
        if not any(
            owners[k] == owner
            and other["area"] >= 2 * mark["area"]
            and math.dist(other["chrom_rgb"], colors[owner]) <= 95
            for k, other in marks.items()
        ):
            continue
        w, h = box[2] - box[0], box[3] - box[1]
        peers = []
        for k, other in marks.items():
            if k == cid or math.dist(rgb, other["chrom_rgb"]) > 25:
                continue
            x, y, right, bottom = other["norm"]
            ratios = ((right - x) / w, (bottom - y) / h, other["area"] / mark["area"])
            if all(0.75 <= ratio <= 1.33 for ratio in ratios) and _box_edge_gap(
                box, other["norm"]
            ) <= max(w, h):
                peers.append(owners[k])
        if len(peers) < 2 or len(set(peers)) != 1:
            continue
        target = peers[0]
        if math.dist(rgb, colors[target]) <= 95 and _box_overlap_and_dist(box, bounds[target])[
            1
        ] <= max(w, h):
            changes[cid] = target
    return changes


def _paired_captions(texts: list[dict], graphics: list[dict]) -> bool:
    captions = [t for t in texts if t.get("relative_size") != "title"]
    beats = {g.get("beat_id") for g in graphics}
    return (
        bool(captions)
        and len(captions) == len(graphics) == len(beats)
        and all(beats)
        and {t.get("beat_id") for t in captions} == beats
    )


def _clear_graphic_anchors(graphics, indices, features, assigned) -> bool:
    """Confirm each whole drawing has a distinct anchor in the intended layout.

    This only checks existing assignments. A competing narration cue near
    the same anchor, a missing drawing or a displaced cluster needs review.
    """
    if any(not item.get("beat_id") for item in graphics):
        return False
    largest = {}
    for cid, component in features.items():
        index = int(assigned[cid])
        if index not in largest or component["area"] > largest[index]["area"]:
            largest[index] = component
    for item in graphics:
        anchor = largest.get(indices[item["id"]])
        if not anchor:
            return False
        _, distance = _box_overlap_and_dist(anchor["norm"], item["bounds"])
        if distance > 125:
            return False
        for other in graphics:
            if other["beat_id"] == item["beat_id"]:
                continue
            _, competing = _box_overlap_and_dist(anchor["norm"], other["bounds"])
            if competing < distance + 25:
                return False
    return True


def _captions_below(roots, captions, height):
    """Identify complete, one-to-one stacks by their clear vertical gap.

    The center of a tall drawing can be closer to the preceding row's words
    than to its own caption. Only use the lower edge when every illustration
    has exactly one aligned caption below it, without an intervening shape.
    """
    paired = {}
    for cid, (left, _, right, bottom) in roots.items():
        candidates = []
        for i, (x, y, end, _) in enumerate(captions):
            overlap = min(right, end) - max(left, x)
            if (
                0 < y - bottom <= height / 8
                and overlap >= 0.8 * min(right - left, end - x)
                and not any(
                    max(a, left) < min(c, right) and b < y and d > bottom
                    for a, b, c, d in roots.values()
                )
            ):
                candidates.append(i)
        if len(candidates) != 1 or candidates[0] in paired.values():
            return {}
        paired[cid] = candidates[0]
    return paired


def column_selectors(image: Path, design: dict) -> list[dict] | None:
    """Measure a single row of separated drawings with one caption per beat.

    A generator may flatten a proposed grid into a horizontal sequence.
    Require empty gutters through the entire drawing band and a complete
    caption inventory. The caller must OCR every resulting word and verify
    disjoint component ownership against the original image.
    """
    texts, graphics = design["texts"], design["graphics"]
    if (
        len(graphics) < 2
        or len(texts) not in (len(graphics) + 1, len(graphics) + 2)
        or any(t.get("embedded_in") for t in texts)
        or any(g.get("kind") != "illustration" or g.get("arrow_route") for g in graphics)
    ):
        return None
    titles = [t for t in texts if t.get("relative_size") == "title"]
    if len(titles) != 1:
        return None
    beats = [g.get("beat_id") for g in graphics]
    captions = [t for t in texts if t not in titles and t.get("beat_id") in beats]
    footer = [t for t in texts if t not in titles and t not in captions]
    if (
        not all(beats)
        or len(set(beats)) != len(beats)
        or [t["beat_id"] for t in captions] != beats
        or len({t["text"] for t in captions}) != len(captions)
    ):
        return None
    rgb = pixel_cache.rgb(image)
    height, width = rgb.shape[:2]
    core = darkest_channel(rgb) < CORE_INK_THRESHOLD
    count, labels, stats, _ = pixel_cache.components(core)
    lines = _detect_text_lines_cv(rgb, labels, stats, count)
    rows = sorted((r["px"] for r in lines if r["count"] >= 2), key=lambda box: box[1])
    if len(rows) != len(texts):
        return None
    title = rows.pop(0)
    tail = [rows.pop()] if footer else []
    rows.sort()
    top, bottom = min(r[1] for r in rows), max(r[3] for r in rows)
    if (
        title[3] >= top
        or max(r[1] for r in rows) >= min(r[3] for r in rows)
        or (tail and tail[0][1] <= bottom)
        or any(a[2] >= b[0] for a, b in zip(rows, rows[1:], strict=False))
    ):
        return None
    # Exclude any lettering above/below the nominal bands, and ink bridging
    # the caption baseline or adjoining columns.
    band = core[title[3] : top]
    if len(band) < 8 or band[:3].any() or band[-3:].any():
        return None
    centers = [(r[0] + r[2]) / 2 for r in rows]
    cuts = [round((a + b) / 2) for a, b in zip(centers, centers[1:], strict=False)]
    occupied = band.any(axis=0)
    for i, x in enumerate(cuts):
        if not occupied[x - 2 : x + 2].any():
            continue
        # A wide drawing can cross the midpoint of its two captions.
        # Accept only a single full-height gutter between the actual words.
        # Never split a stroke or choose among multiple possible divisions.
        left, right = rows[i][2], rows[i + 1][0]
        blank = ~occupied[left:right]
        edges = np.flatnonzero(np.diff(np.r_[False, blank, False])).reshape(-1, 2)
        gaps = [(a, b) for a, b in edges if b - a >= 4]
        if len(gaps) != 1:
            return None
        start, stop = gaps[0]
        cuts[i] = left + int((start + stop) // 2)
    regions = []

    def add(item, kind, box):
        x, y, right, end = box
        bounds = dict(
            x=x * 1000 / width,
            y=y * 1000 / height,
            width=(right - x) * 1000 / width,
            height=(end - y) * 1000 / height,
        )
        regions.append(
            dict(
                id=item["id"],
                kind=kind,
                description=item.get("description", item["id"]),
                pixel_mode="all",
                boxes=[bounds],
            )
        )

    for text, box in zip(titles + captions + footer, [title] + rows + tail, strict=False):
        add(text, "text", box)
    for i, (left, right) in enumerate(zip([0] + cuts, cuts + [width], strict=False)):
        panel = band[:, left:right]
        x, y, w, h = cv2.boundingRect(panel.view(np.uint8))
        x += left
        y += title[3]
        overlap = min(x + w, rows[i][2]) - max(x, rows[i][0])
        if (
            w <= 0
            or h <= 0
            or panel.sum() < max(64, core.size * 0.0005)
            or overlap < 0.8 * min(w, rows[i][2] - rows[i][0])
            or rows[i][1] - y - h > height / 5
        ):
            return None
        add(graphics[i], "graphic", (x, y, x + w, y + h))
    return regions


def _recover_captioned_illustrations(
    rgb: np.ndarray,
    labels: np.ndarray,
    stats: np.ndarray,
    text_boxes: dict[str, tuple[int, int, int, int]],
    text_owners: np.ndarray,
    texts: list[dict],
    graphics: list[dict],
    indices: dict[str, int],
) -> np.ndarray | None:
    """Recover a shifted board only when each illustration has a unique nearby caption.

    A pale paper texture can trigger a large ownership error after resizing. It
    is unsafe to just raise the haze budget: a shifted drawing may have donated
    its fill to the wrong graphic, or a shadow may have merged with a caption.
    Require independent evidence from dark letter cores and whole illustrations.
    """
    captions = [t for t in texts if t.get("relative_size") != "title"]
    if not _paired_captions(texts, graphics) or any(
        g.get("kind") != "illustration" or g.get("arrow_route") for g in graphics
    ):
        return None
    by_beat = {g.get("beat_id"): g for g in graphics}

    # Use only solid black cores to separate letters from light contact shadows.
    # Match each newly measured line to an existing anchor and require one
    # component per visible character. Ambiguous, merged or missing text falls back.
    dark = np.maximum(np.maximum(rgb[:, :, 0], rgb[:, :, 1]), rgb[:, :, 2]) < 48
    count, components, dark_stats, _ = pixel_cache.components(dark)
    lines = _detect_text_lines_cv(rgb, components, dark_stats, count)
    centers, caption_boxes = [], []
    caption_owners = np.zeros(count, dtype=np.uint16)
    for t in captions:
        anchor = text_boxes[t["id"]]
        length = len("".join(t["text"].split()))
        matches = [
            line
            for line in lines
            if line["count"] == length
            and length >= 2
            and _box_contain_frac(anchor, line["px"]) >= 0.80
            and _box_contain_frac(line["px"], anchor) >= 0.45
        ]
        if len(matches) != 1:
            return None
        line = matches[0]
        x, y, right, bottom = line["px"]
        if (
            any(g["h"] < (bottom - y) * 0.28 for g in line["glyphs"])
            or caption_owners[line["cids"]].any()
        ):
            return None
        caption_owners[line["cids"]] = indices[t["id"]]
        centers.append(((x + right) / 2, (y + bottom) / 2))
        caption_boxes.append(line["px"])

    # A closed outline and a detached interior (e.g. a gauge's liquid)
    # belong together. Never split a nested component to satisfy a missing item.
    boxes = {}
    for cid, (x, y, w, h, area) in enumerate(stats):
        if cid and not text_owners[cid] and area >= 20:
            boxes[cid] = (x, y, x + w, y + h)
    if len(boxes) > 128:
        return None
    roots = {
        cid: box
        for cid, box in boxes.items()
        if not any(
            cid != other and _box_contain_frac(box, outer) == 1 for other, outer in boxes.items()
        )
    }
    if len(roots) != len(graphics):
        return None
    below = _captions_below(roots, caption_boxes, rgb.shape[0])
    owners = text_owners.copy()
    placements = []
    for cid, box in roots.items():
        if stats[cid, cv2.CC_STAT_AREA] < max(64, dark.size * 0.0005):
            return None
        x, y, right, bottom = box
        center = ((x + right) / 2, (y + bottom) / 2)
        nearest = sorted((math.dist(center, c), i) for i, c in enumerate(centers))
        distance, i = nearest[0]
        if distance > 0.25 * min(rgb.shape[:2]) or (
            len(nearest) > 1 and distance > nearest[1][0] * 0.8
        ):
            if cid not in below:
                return None
            i = below[cid]
        graphic = by_beat[captions[i]["beat_id"]]
        bounds = graphic["bounds"]
        planned = (bounds["x"] + bounds["width"] / 2, bounds["y"] + bounds["height"] / 2)
        # Keep a one-to-one match, preserving clearly separated rows and columns.
        for prev_i, prev_planned, prev_actual in placements:
            if i == prev_i or any(
                abs(a - b) > 100 and (a - b) * (c - d) <= 0
                for a, b, c, d in zip(planned, prev_planned, center, prev_actual, strict=False)
            ):
                return None
        placements.append((i, planned, center))
        for child, inner in boxes.items():
            if _box_contain_frac(inner, box) == 1:
                if owners[child]:
                    return None
                owners[child] = indices[graphic["id"]]

    # Attach the narrow antialias fringe to its closest dark stroke. A
    # neighboring illustration's black outline remains with the illustration.
    seeds = owners[labels]
    for x, y, right, bottom in caption_boxes:
        roi = np.s_[max(y - 4, 0) : bottom + 4, max(x - 4, 0) : right + 4]
        dist, nearest = ndimage.distance_transform_edt(~dark[roi], return_indices=True)
        ids = caption_owners[components[roi][nearest[0], nearest[1]]]
        fringe = (ids != 0) & (dist <= 2.25) & (np.ptp(rgb[roi], axis=2) < 25)
        seeds[roi][fringe] = ids[fringe]
    # Partition the pale texture too. The renderer intersects the masks with
    # source_content after resizing, including any new Lanczos edge pixels.
    nearest = ndimage.distance_transform_edt(
        seeds == 0, return_indices=True, return_distances=False
    )
    return seeds[nearest[0], nearest[1]]


def map_scene_locally(
    image: Path,
    scene: dict,
    design: dict,
    work: Path,
    tag: str,
    output_size: tuple[int, int],
    *,
    extend_unresolved_paper: bool = False,
) -> LocalInspectionResult:
    """Fast zero-OCR, zero-QA OpenCV pixel-to-region mapper (~0.2-0.8s/scene).

    Maps every source ink pixel to its planned text/graphic region ID without running RapidOCR,
    spell-checking, heading-offset rejection, or artwork editing. Never emits blockers; if a scene
    contains embedded text inside colored fills or truly unresolvable component starvation, returns
    passed=False with blockers=[] so the caller can invoke one selector-only Annotation fallback.
    """
    texts = design.get("texts", [])
    graphics = design.get("graphics", [])
    if not graphics:
        return LocalInspectionResult(False, reason="no graphics defined", ocr_available=False)
    if any(t.get("embedded_in") for t in texts):
        return LocalInspectionResult(
            False,
            reason="embedded text inside colored graphic needs selector mapping",
            ocr_available=False,
        )

    source = pixel_cache.board(image)
    rgb = source.rgb()
    height, width = rgb.shape[:2]
    minimum = darkest_channel(rgb)
    strong = minimum < BACKGROUND_THRESHOLD
    if not strong.any():
        return LocalInspectionResult(
            False, reason="image contains no dark ink", ocr_available=False
        )
    core = minimum < CORE_INK_THRESHOLD
    if not core.any():
        core = strong

    num_labels, labels, stats, centroids = pixel_cache.components(core)
    if num_labels <= 1:
        return LocalInspectionResult(
            False, reason="no connected ink components", ocr_available=False
        )

    lines = _detect_text_lines_cv(rgb, labels, stats, num_labels)
    assigned_lines = _assign_texts_cv(lines, texts, graphics)
    if assigned_lines is None:
        return LocalInspectionResult(
            False,
            reason=f"could not locally cluster all {len(texts)} text labels (found {len(lines)} neutral text clusters)",
            metrics={"unresolved_text_layout": True},
            ocr_available=False,
        )

    all_regions = [
        {
            "id": t["id"],
            "kind": "text",
            "description": f"Locally mapped text {t['text']!r}",
            "pixel_mode": "all",
        }
        for t in texts
    ] + [
        {
            "id": g["id"],
            "kind": "graphic",
            "description": g.get("description", g["id"])[:200],
            "pixel_mode": "all",
        }
        for g in graphics
    ]
    id_to_index = {r["id"]: idx for idx, r in enumerate(all_regions, 1)}
    comp_owner = np.zeros(num_labels, dtype=np.uint16)
    text_comp_ids: set[int] = set()
    text_boxes_px: dict[str, tuple[int, int, int, int]] = {}
    for t in texts:
        idx_val = id_to_index[t["id"]]
        t_idxs = assigned_lines[t["id"]]
        xs1, ys1, xs2, ys2 = [], [], [], []
        for li in t_idxs:
            ln = lines[li]
            xs1.append(ln["px"][0])
            ys1.append(ln["px"][1])
            xs2.append(ln["px"][2])
            ys2.append(ln["px"][3])
            for cid in ln["cids"]:
                if cid in text_comp_ids:
                    return LocalInspectionResult(
                        False,
                        reason=f"overlapping text components around {t['id']!r}",
                        ocr_available=False,
                    )
                text_comp_ids.add(cid)
                comp_owner[cid] = idx_val
        if not xs1:
            return LocalInspectionResult(
                False, reason=f"no ink matched for text {t['id']!r}", ocr_available=False
            )
        text_boxes_px[t["id"]] = (min(xs1), min(ys1), max(xs2), max(ys2))

    # Interior sweep: claim any unclaimed neutral-black glyph component (e.g. a narrow 'I'/'1',
    # oversized 'S', apostrophe, or '?' dot) sitting inside an assigned text label's bounding box
    # so no graphic can ever steal a missing letter from a title or label.
    sweep_pad = max(4, round(min(width, height) * 0.005))
    for cid in range(1, num_labels):
        if cid in text_comp_ids:
            continue
        cx, cy, cw, ch, area = (int(v) for v in stats[cid])
        if area < 4 or ch > height * 0.18 or cw > width * 0.16:
            continue
        best_tid = None
        for tid, (tx1, ty1, tx2, ty2) in text_boxes_px.items():
            box_h = max(1, ty2 - ty1)
            if (
                cx >= tx1 - sweep_pad
                and cx + cw <= tx2 + sweep_pad
                and cy >= ty1 - sweep_pad
                and cy + ch <= ty2 + sweep_pad
                and ch <= box_h * 1.18
            ):
                best_tid = tid
                break
        if best_tid is None:
            continue
        comp_mask = labels[cy : cy + ch, cx : cx + cw] == cid
        pix = rgb[cy : cy + ch, cx : cx + cw][comp_mask]
        chroma = float((pix.max(axis=1).astype(np.int16) - pix.min(axis=1).astype(np.int16)).mean())
        luma = float(pix.mean())
        if (
            chroma <= 32.0
            and luma <= 165.0
            and not _is_gray_filled_shape(pix, cw, ch, width, height)
        ):
            text_comp_ids.add(cid)
            comp_owner[cid] = id_to_index[best_tid]

    # Row dividers from mapped labels that sit horizontally between stacked graphic panels.
    row_limits = {g["id"]: [0.0, float(height)] for g in graphics}
    graphic_spans = [
        (y, y + h)
        for cid, (_, y, _, h, area) in enumerate(stats)
        if cid and cid not in text_comp_ids and area >= 20
    ]
    caption_padding = max(2, height // 400)
    for t in texts:
        if t.get("relative_size") != "label" or t["id"] not in text_boxes_px:
            continue
        _, top, _, bottom = text_boxes_px[t["id"]]
        if (
            not any(end <= top for _, end in graphic_spans)
            or not any(y >= bottom for y, _ in graphic_spans)
            or any(
                y < bottom + caption_padding and end > top - caption_padding
                for y, end in graphic_spans
            )
        ):
            continue
        label_top = float(t["bounds"]["y"])
        label_bottom = label_top + float(t["bounds"]["height"])
        above = [
            g["id"]
            for g in graphics
            if float(g["bounds"]["y"]) + float(g["bounds"]["height"]) <= label_top
        ]
        below = [g["id"] for g in graphics if float(g["bounds"]["y"]) >= label_bottom]
        if not above or not below or len(above) + len(below) != len(graphics):
            continue
        divider = (top + bottom) / 2.0
        for gid in above:
            row_limits[gid][1] = min(row_limits[gid][1], divider)
        for gid in below:
            row_limits[gid][0] = max(row_limits[gid][0], divider)

    def _same_row(cid: int, gid: str) -> bool:
        top, bottom = row_limits[gid]
        return top <= centroids[cid, 1] <= bottom

    # Precompute component visual signatures and planned graphic color/kind targets so shifted
    # rows never swap monochrome connectors (arrow/leader_line) with vividly colored illustrations.
    tiny_limit = 20
    comp_feats: dict[int, dict[str, Any]] = {}
    for cid in range(1, num_labels):
        if cid in text_comp_ids:
            continue
        cx, cy, cw, ch, area = (int(v) for v in stats[cid])
        if area < tiny_limit:
            continue
        comp_mask = labels[cy : cy + ch, cx : cx + cw] == cid
        pix = rgb[cy : cy + ch, cx : cx + cw][comp_mask].astype(np.float32)
        pix_chroma = pix.max(axis=1) - pix.min(axis=1)
        mean_chroma = float(pix_chroma.mean())
        chrom_sel = pix_chroma >= 28.0
        chrom_frac = float(chrom_sel.mean())
        chrom_rgb = (
            tuple(float(v) for v in pix[chrom_sel].mean(axis=0)) if chrom_sel.any() else None
        )
        pix_luma = pix.mean(axis=1)
        gray_fill_frac = float((pix_luma >= 155.0).mean())
        comp_norm = (
            cx / width * 1000.0,
            cy / height * 1000.0,
            (cx + cw) / width * 1000.0,
            (cy + ch) / height * 1000.0,
        )
        comp_feats[cid] = {
            "area": area,
            "norm": comp_norm,
            "cx": (comp_norm[0] + comp_norm[2]) / 2.0,
            "cy": (comp_norm[1] + comp_norm[3]) / 2.0,
            "norm_box_area": (comp_norm[2] - comp_norm[0]) * (comp_norm[3] - comp_norm[1]),
            "mean_chroma": mean_chroma,
            "chrom_frac": chrom_frac,
            "chrom_rgb": chrom_rgb,
            "gray_fill_frac": gray_fill_frac,
            "is_colored": (mean_chroma >= 24.0 or chrom_frac >= 0.10),
        }

    graphic_feats: dict[str, dict[str, Any]] = {}
    has_mono_connector = False
    for g in graphics:
        rgb_plan = _parse_hex_rgb(str(g.get("fill_color") or ""))
        plan_chroma = (max(rgb_plan) - min(rgb_plan)) if rgb_plan is not None else 0.0
        plan_luma = (sum(rgb_plan) / 3.0) if rgb_plan is not None else 0.0
        is_conn = g.get("kind") in {"arrow", "leader_line"} or bool(
            str(g.get("arrow_route") or "").strip()
        )
        bw = max(1.0, float(g["bounds"]["width"]))
        bh = max(1.0, float(g["bounds"]["height"]))
        is_colored_plan = rgb_plan is not None and plan_chroma >= 28.0
        if is_conn and not is_colored_plan:
            has_mono_connector = True
        graphic_feats[g["id"]] = {
            "is_connector": is_conn,
            "plan_rgb": rgb_plan,
            "plan_chroma": plan_chroma,
            "plan_luma": plan_luma,
            "is_muted_gray": (
                not is_conn and rgb_plan is not None and plan_chroma < 28.0 and plan_luma >= 150.0
            ),
            "is_colored_plan": is_colored_plan,
            "plan_box_area": bw * bh,
        }

    def _compat_bonus(cid: int, gid: str, dist: float = 0.0, ov: float = 0.0) -> float:
        cf = comp_feats.get(cid)
        if cf is None:
            return 0.0
        gf = graphic_feats[gid]
        bonus = 0.0
        if gf["is_connector"]:
            if not gf["is_colored_plan"]:
                if cf["is_colored"]:
                    bonus -= 900.0
                elif cf["gray_fill_frac"] >= 0.45 and cf["norm_box_area"] >= 6000.0:
                    bonus -= 650.0
                elif (
                    dist <= 75.0
                    and cf["gray_fill_frac"] < 0.35
                    and cf["norm_box_area"] <= max(6500.0, gf["plan_box_area"] * 3.5)
                ):
                    bonus += 25.0
            if cf["norm_box_area"] > max(8000.0, gf["plan_box_area"] * 4.0):
                bonus -= 350.0
            return bonus

        # Decay color-match bonuses smoothly beyond 75u so a distant graphic never steals a small
        # accent piece sitting inside a neighbor's pile across the canvas.
        color_scale = max(0.0, 1.0 - max(0.0, dist - 75.0) / 75.0)
        if gf["is_colored_plan"] and cf["chrom_rgb"] is not None and gf["plan_rgb"] is not None:
            rgb_dist = math.sqrt(
                sum((a - b) ** 2 for a, b in zip(cf["chrom_rgb"], gf["plan_rgb"], strict=False))
            )
            if rgb_dist <= 95.0:
                bonus += color_scale * 220.0 * (1.0 - rgb_dist / 120.0)
            elif rgb_dist >= 165.0 and cf["mean_chroma"] >= 30.0:
                bonus -= 220.0 * color_scale
        elif gf["is_muted_gray"]:
            if cf["is_colored"] and cf["mean_chroma"] >= 35.0:
                bonus -= 100.0 if ov >= 0.30 else 220.0
            elif cf["gray_fill_frac"] >= 0.35:
                bonus += 140.0 * color_scale
        if (
            dist <= 75.0
            and has_mono_connector
            and gf["is_colored_plan"]
            and not cf["is_colored"]
            and cf["gray_fill_frac"] < 0.25
            and cf["norm_box_area"] < min(5000.0, gf["plan_box_area"] * 0.35)
        ):
            bonus -= 20.0
        return bonus

    def _validate_graphic_assignment(trial_owner: np.ndarray) -> str:
        """Verify assigned graphic masks obey connector color and endpoint-order topology."""
        idx_to_gid = {id_to_index[g["id"]]: g["id"] for g in graphics}
        by_gid: dict[str, list[dict[str, Any]]] = {g["id"]: [] for g in graphics}
        for cid, cf in comp_feats.items():
            gid = idx_to_gid.get(int(trial_owner[cid]))
            if gid is not None:
                by_gid[gid].append(cf)

        centers: dict[str, tuple[float, float]] = {}
        for g in graphics:
            gid = g["id"]
            items = by_gid[gid]
            if not items:
                continue
            tot_a = sum(it["area"] for it in items)
            cx = sum(it["cx"] * it["area"] for it in items) / max(1, tot_a)
            cy = sum(it["cy"] * it["area"] for it in items) / max(1, tot_a)
            centers[gid] = (cx, cy)
            gf = graphic_feats[gid]
            if gf["is_connector"] and not gf["is_colored_plan"]:
                mean_chr = sum(it["mean_chroma"] * it["area"] for it in items) / max(1, tot_a)
                chrom_share = sum(it["chrom_frac"] * it["area"] for it in items) / max(1, tot_a)
                max_box = max(it["norm_box_area"] for it in items)
                if (mean_chr >= 32.0 or chrom_share >= 0.25) and max_box >= 6000.0:
                    return f"monochrome connector {gid!r} matched chromatic graphic (chroma={mean_chr:.1f})"

        graphics_by_id = {g["id"]: g for g in graphics}
        for g in graphics:
            gid = g["id"]
            if not graphic_feats[gid]["is_connector"]:
                continue
            src_id = str(g.get("source_id") or "")
            dst_id = str(g.get("destination_id") or "")
            if not src_id or not dst_id or src_id == dst_id:
                continue
            if src_id not in centers or dst_id not in centers or gid not in centers:
                continue
            src_b, conn_b, dst_b = (
                graphics_by_id[src_id]["bounds"],
                g["bounds"],
                graphics_by_id[dst_id]["bounds"],
            )
            sp = (
                float(src_b["x"]) + float(src_b["width"]) / 2.0,
                float(src_b["y"]) + float(src_b["height"]) / 2.0,
            )
            cp = (
                float(conn_b["x"]) + float(conn_b["width"]) / 2.0,
                float(conn_b["y"]) + float(conn_b["height"]) / 2.0,
            )
            dp = (
                float(dst_b["x"]) + float(dst_b["width"]) / 2.0,
                float(dst_b["y"]) + float(dst_b["height"]) / 2.0,
            )
            dx, dy = dp[0] - sp[0], dp[1] - sp[1]
            sa, ca, da = centers[src_id], centers[gid], centers[dst_id]
            if abs(dx) >= abs(dy) and abs(dx) >= 80.0:
                sign = 1.0 if dx > 0 else -1.0
                if sign * (cp[0] - sp[0]) > 20.0 and sign * (dp[0] - cp[0]) > 20.0:
                    if sign * (ca[0] - sa[0]) < -25.0 or sign * (da[0] - ca[0]) < -25.0:
                        return f"connector {gid!r} inverted relative to {src_id!r}->{dst_id!r}"
            elif abs(dy) > abs(dx) and abs(dy) >= 80.0:
                sign = 1.0 if dy > 0 else -1.0
                if sign * (cp[1] - sp[1]) > 20.0 and sign * (dp[1] - cp[1]) > 20.0:
                    if sign * (ca[1] - sa[1]) < -25.0 or sign * (da[1] - ca[1]) < -25.0:
                        return f"connector {gid!r} inverted relative to {src_id!r}->{dst_id!r}"
        return ""

    def _assign_graphics_map(
        bounds_by_id: dict[str, dict], *, min_graphic_ink: int = 10
    ) -> tuple[np.ndarray | None, str]:
        trial_owner = comp_owner.copy()
        ink_counts: dict[str, int] = {g["id"]: 0 for g in graphics}
        tiny_cids: list[int] = []
        for cid in range(1, num_labels):
            if cid in text_comp_ids:
                continue
            cx, cy, cw, ch, area = stats[cid]
            if area < tiny_limit:
                tiny_cids.append(cid)
                continue
            comp_norm = comp_feats[cid]["norm"]
            cands = [g for g in graphics if _same_row(cid, g["id"])] or graphics
            best_g = max(
                cands,
                key=lambda g: (lambda ov, d: ov * 1000.0 - d + _compat_bonus(cid, g["id"], d, ov))(
                    *_box_overlap_and_dist(comp_norm, bounds_by_id[g["id"]])
                ),
            )
            trial_owner[cid] = id_to_index[best_g["id"]]
            ink_counts[best_g["id"]] += int(area)

        if tiny_cids:
            base_owners = trial_owner[labels]
            idx_to_gid = {id_to_index[g["id"]]: g["id"] for g in graphics}
            for cid in tiny_cids:
                cx, cy, cw, ch, area = map(int, stats[cid])
                assigned_idx = _nearby_owner(base_owners, cx + cw // 2, cy + ch // 2)
                if assigned_idx == 0:
                    comp_norm = (
                        cx / width * 1000.0,
                        cy / height * 1000.0,
                        (cx + cw) / width * 1000.0,
                        (cy + ch) / height * 1000.0,
                    )
                    best_g = max(
                        graphics,
                        key=lambda g: (lambda ov, d: ov * 1000.0 - d)(
                            *_box_overlap_and_dist(comp_norm, bounds_by_id[g["id"]])
                        ),
                    )
                    assigned_idx = id_to_index[best_g["id"]]
                trial_owner[cid] = assigned_idx
                if assigned_idx in idx_to_gid:
                    ink_counts[idx_to_gid[assigned_idx]] += int(area)

        # Starved-graphic secondary-component rescue (color/kind-aware so connectors never steal colored icons).
        starved = [g for g in graphics if ink_counts[g["id"]] < min_graphic_ink]
        if starved:
            by_owner: dict[str, list[tuple[int, int, tuple[float, float, float, float]]]] = {
                g["id"]: [] for g in graphics
            }
            idx_to_gid = {id_to_index[g["id"]]: g["id"] for g in graphics}
            for cid, cf in comp_feats.items():
                owner_gid = idx_to_gid.get(int(trial_owner[cid]))
                if owner_gid is not None:
                    by_owner[owner_gid].append((cf["area"], cid, cf["norm"]))
            donors: list[tuple[str, int, int, tuple[float, float, float, float]]] = []
            for donor_gid, items in by_owner.items():
                if len(items) < 2:
                    continue
                items.sort(key=lambda item: item[0], reverse=True)
                anchor_area = items[0][0]
                for area, cid, comp_norm in items[1:]:
                    if area >= max(20, min_graphic_ink) and anchor_area >= max(
                        min_graphic_ink * 2, area
                    ):
                        donors.append((donor_gid, area, cid, comp_norm))
            pair_candidates = []
            for g in starved:
                gid = g["id"]
                gf = graphic_feats[gid]
                tb = bounds_by_id[gid]
                tcx = float(tb["x"]) + float(tb["width"]) / 2.0
                tcy = float(tb["y"]) + float(tb["height"]) / 2.0
                for donor_gid, area, cid, comp_norm in donors:
                    if not _same_row(cid, gid):
                        continue
                    cf = comp_feats[cid]
                    if gf["is_connector"] and not gf["is_colored_plan"] and cf["is_colored"]:
                        continue
                    ov, dist = _box_overlap_and_dist(comp_norm, tb)
                    ccx, ccy = cf["cx"], cf["cy"]
                    cdist = math.hypot(ccx - tcx, ccy - tcy)
                    if dist <= 220.0:
                        compat = _compat_bonus(cid, gid, dist, ov)
                        pair_candidates.append(
                            (dist - compat * 0.25, dist, cdist, -ov, gid, donor_gid, area, cid)
                        )
            pair_candidates.sort()
            used_cids: set[int] = set()
            rescued_gids: set[str] = set()
            for _, _, _, _, target_gid, donor_gid, area, cid in pair_candidates:
                if target_gid in rescued_gids or cid in used_cids:
                    continue
                if ink_counts[donor_gid] - area < max(min_graphic_ink * 2, area):
                    continue
                used_cids.add(cid)
                rescued_gids.add(target_gid)
                trial_owner[cid] = id_to_index[target_gid]
                ink_counts[donor_gid] -= area
                ink_counts[target_gid] += area

        # Satellite / motion-streak reattachment: if a small secondary stroke (e.g. stopwatch motion
        # lines or a detached puzzle piece) sits right beside/inside a neighbor graphic's primary
        # anchor while far from its own assigned anchor, reattach it cleanly to the neighbor.
        idx_to_gid = {id_to_index[g["id"]]: g["id"] for g in graphics}
        anchors: dict[str, tuple[int, int, tuple[float, float, float, float]]] = {}
        for cid, cf in comp_feats.items():
            gid = idx_to_gid.get(int(trial_owner[cid]))
            if gid is None:
                continue
            prev = anchors.get(gid)
            if prev is None or cf["area"] > prev[0]:
                anchors[gid] = (cf["area"], cid, cf["norm"])
        # Expand each graphic's local cluster envelope using components already within 35u of its anchor.
        cluster_boxes: dict[str, tuple[float, float, float, float]] = {
            gid: box for gid, (_, _, box) in anchors.items()
        }
        for cid, cf in comp_feats.items():
            gid = idx_to_gid.get(int(trial_owner[cid]))
            if gid is None or gid not in cluster_boxes:
                continue
            if _box_edge_gap(cf["norm"], anchors[gid][2]) <= 35.0:
                bx1, by1, bx2, by2 = cluster_boxes[gid]
                cx1, cy1, cx2, cy2 = cf["norm"]
                cluster_boxes[gid] = (min(bx1, cx1), min(by1, cy1), max(bx2, cx2), max(by2, cy2))
        for cid, cf in comp_feats.items():
            owner_gid = idx_to_gid.get(int(trial_owner[cid]))
            if owner_gid is None or owner_gid not in anchors:
                continue
            own_area, own_anchor_cid, own_box = anchors[owner_gid]
            if cid == own_anchor_cid or cf["area"] >= own_area * 0.45:
                continue
            gap_own = _box_edge_gap(cf["norm"], own_box)
            if gap_own < 75.0:
                continue
            best_other = None
            best_gap = 1e9
            for other_gid, other_box in cluster_boxes.items():
                if other_gid == owner_gid or not _same_row(cid, other_gid):
                    continue
                if ink_counts[other_gid] < cf["area"] * 1.5:
                    continue
                other_gf = graphic_feats[other_gid]
                if (
                    other_gf["is_connector"]
                    and not other_gf["is_colored_plan"]
                    and cf["is_colored"]
                ):
                    continue
                gap_other = _box_edge_gap(cf["norm"], other_box)
                if gap_other < best_gap:
                    best_gap = gap_other
                    best_other = other_gid
            if best_other is not None and (
                (not cf["is_colored"] and best_gap <= 35.0)
                or (best_gap <= 18.0 and gap_own >= 110.0)
            ):
                if ink_counts[owner_gid] - cf["area"] >= min_graphic_ink:
                    trial_owner[cid] = id_to_index[best_other]
                    ink_counts[owner_gid] -= cf["area"]
                    ink_counts[best_other] += cf["area"]

        colors = {
            idx: graphic_feats[gid]["plan_rgb"]
            for idx, gid in idx_to_gid.items()
            if graphic_feats[gid]["is_colored_plan"] and not graphic_feats[gid]["is_connector"]
        }
        targets = {idx: bounds_by_id[gid] for idx, gid in idx_to_gid.items()}
        for cid, new_idx in _repeated_mark_owners(comp_feats, trial_owner, targets, colors).items():
            old_gid, new_gid = idx_to_gid[trial_owner[cid]], idx_to_gid[new_idx]
            area = comp_feats[cid]["area"]
            if _same_row(cid, new_gid) and ink_counts[old_gid] - area >= min_graphic_ink:
                trial_owner[cid] = new_idx
                ink_counts[old_gid] -= area
                ink_counts[new_gid] += area

        # Dual-connector source alignment: when two connectors feed the same destination (or sit
        # stacked vertically/horizontally), ensure each connector owns the arrow closest to its
        # actual painted source_id & destination_id endpoints (fixes crossed/swapped dual arrows).
        conn_graphics = [
            g
            for g in graphics
            if graphic_feats[g["id"]]["is_connector"]
            and g.get("source_id") in anchors
            and g.get("destination_id") in anchors
        ]
        if len(conn_graphics) >= 2:

            def _conn_box(gid: str) -> tuple[float, float, float, float] | None:
                boxes = [
                    cf["norm"]
                    for cid, cf in comp_feats.items()
                    if idx_to_gid.get(int(trial_owner[cid])) == gid
                ]
                if not boxes:
                    return None
                return (
                    min(b[0] for b in boxes),
                    min(b[1] for b in boxes),
                    max(b[2] for b in boxes),
                    max(b[3] for b in boxes),
                )

            def _endpoint_cost(box: tuple[float, float, float, float], g_obj: dict) -> float:
                src_b = cluster_boxes.get(g_obj["source_id"], anchors[g_obj["source_id"]][2])
                dst_b = cluster_boxes.get(
                    g_obj["destination_id"], anchors[g_obj["destination_id"]][2]
                )
                return _box_edge_gap(box, src_b) + _box_edge_gap(box, dst_b)

            for i in range(len(conn_graphics)):
                ga = conn_graphics[i]
                for j in range(i + 1, len(conn_graphics)):
                    gb = conn_graphics[j]
                    if (
                        ga["source_id"] == gb["source_id"]
                        and ga["destination_id"] == gb["destination_id"]
                    ):
                        continue
                    ba, bb = _conn_box(ga["id"]), _conn_box(gb["id"])
                    if ba is None or bb is None:
                        continue
                    cur_cost = _endpoint_cost(ba, ga) + _endpoint_cost(bb, gb)
                    swap_cost = _endpoint_cost(bb, ga) + _endpoint_cost(ba, gb)
                    if swap_cost + 50.0 < cur_cost:
                        idx_a, idx_b = id_to_index[ga["id"]], id_to_index[gb["id"]]
                        for cid in range(1, num_labels):
                            if trial_owner[cid] == idx_a:
                                trial_owner[cid] = idx_b
                            elif trial_owner[cid] == idx_b:
                                trial_owner[cid] = idx_a
                        ink_counts[ga["id"]], ink_counts[gb["id"]] = (
                            ink_counts[gb["id"]],
                            ink_counts[ga["id"]],
                        )

        pixel_splits: dict[int, np.ndarray] = {}
        still_starved = [g for g in graphics if ink_counts[g["id"]] < min_graphic_ink]
        if still_starved:
            # Shared-baseline / touching-border pixel split: when two or more separately-cued
            # graphics (e.g. bar-chart columns on one horizontal axis) fused into one connected
            # component, partition ONLY that fused component's pixels by color + planned-box watershed.
            idx_to_gid = {id_to_index[g["id"]]: g["id"] for g in graphics}
            g_by_id = {g["id"]: g for g in graphics}
            fused_groups: dict[int, list[dict]] = {}
            for sg in still_starved:
                sg_feat = graphic_feats[sg["id"]]
                sb = bounds_by_id[sg["id"]]
                sb_t = (
                    float(sb["x"]),
                    float(sb["y"]),
                    float(sb["x"]) + float(sb["width"]),
                    float(sb["y"]) + float(sb["height"]),
                )
                sb_area = max(1.0, float(sb["width"]) * float(sb["height"]))
                best_cid = None
                best_score = -1e9
                for cid, cf in comp_feats.items():
                    owner_gid = idx_to_gid.get(int(trial_owner[cid]))
                    if owner_gid is None or owner_gid == sg["id"]:
                        continue
                    if (
                        sg_feat["is_connector"]
                        and not sg_feat["is_colored_plan"]
                        and cf["is_colored"]
                    ):
                        continue
                    cn = cf["norm"]
                    iw = max(0.0, min(cn[2], sb_t[2]) - max(cn[0], sb_t[0]))
                    ih = max(0.0, min(cn[3], sb_t[3]) - max(cn[1], sb_t[1]))
                    cov = (iw * ih) / sb_area
                    egap = _box_edge_gap(cn, sb_t)
                    if sg_feat["is_connector"] and not sg_feat["is_colored_plan"] and egap > 10.0:
                        continue
                    if cov < 0.15 and egap > 60.0:
                        continue
                    # Must be large enough to hold multiple fused graphics (avoid splitting a single small icon).
                    ob = bounds_by_id[owner_gid]
                    if (
                        (cn[2] - cn[0]) < float(ob["width"]) * 1.15
                        and (cn[3] - cn[1]) < float(ob["height"]) * 1.15
                        and cov < 0.25
                    ):
                        continue
                    score = cov * 1000.0 - egap
                    if score > best_score:
                        best_score = score
                        best_cid = cid
                if best_cid is not None:
                    owner_gid = idx_to_gid[int(trial_owner[best_cid])]
                    grp = fused_groups.setdefault(best_cid, [g_by_id[owner_gid]])
                    if all(item["id"] != sg["id"] for item in grp):
                        grp.append(sg)
            for cid, grp in fused_groups.items():
                if len(grp) < 2:
                    continue
                cx, cy, cw, ch, _ = (int(v) for v in stats[cid])
                sub_mask = labels[cy : cy + ch, cx : cx + cw] == cid
                sub_rgb = rgb[cy : cy + ch, cx : cx + cw].astype(np.float32)
                sub_luma = sub_rgb.mean(axis=2)
                ys_loc, xs_loc = np.where(sub_mask)
                if len(ys_loc) < min_graphic_ink * len(grp):
                    continue
                nx = (xs_loc + cx) / width * 1000.0
                ny = (ys_loc + cy) / height * 1000.0
                n_grp = len(grp)
                # Map the group's planned union bbox onto the actual painted component bbox so shifted
                # bar charts / touching diagrams still split right between their true painted halves.
                acx1, acy1, acx2, acy2 = comp_feats[cid]["norm"]
                ux1 = min(float(bounds_by_id[g["id"]]["x"]) for g in grp)
                uy1 = min(float(bounds_by_id[g["id"]]["y"]) for g in grp)
                ux2 = max(
                    float(bounds_by_id[g["id"]]["x"]) + float(bounds_by_id[g["id"]]["width"])
                    for g in grp
                )
                uy2 = max(
                    float(bounds_by_id[g["id"]]["y"]) + float(bounds_by_id[g["id"]]["height"])
                    for g in grp
                )
                uw, uh = max(1.0, ux2 - ux1), max(1.0, uy2 - uy1)
                aw, ah = max(1.0, acx2 - acx1), max(1.0, acy2 - acy1)
                box_dists = np.empty((n_grp, len(ys_loc)), dtype=np.float32)
                color_bonus = np.zeros((n_grp, len(ys_loc)), dtype=np.float32)
                px_rgb = sub_rgb[ys_loc, xs_loc]
                px_luma = sub_luma[ys_loc, xs_loc]
                px_chroma = px_rgb.max(axis=1) - px_rgb.min(axis=1)
                interior = px_luma >= 95.0
                for gi, gobj in enumerate(grp):
                    gb = bounds_by_id[gobj["id"]]
                    gx1 = acx1 + (float(gb["x"]) - ux1) / uw * aw
                    gy1 = acy1 + (float(gb["y"]) - uy1) / uh * ah
                    gx2 = acx1 + (float(gb["x"]) + float(gb["width"]) - ux1) / uw * aw
                    gy2 = acy1 + (float(gb["y"]) + float(gb["height"]) - uy1) / uh * ah
                    dx = np.maximum(0.0, np.maximum(gx1 - nx, nx - gx2))
                    dy = np.maximum(0.0, np.maximum(gy1 - ny, ny - gy2))
                    cd = np.hypot(nx - (gx1 + gx2) * 0.5, ny - (gy1 + gy2) * 0.5)
                    box_dists[gi] = np.hypot(dx, dy) + 0.15 * cd
                    gf = graphic_feats[gobj["id"]]
                    prgb = gf["plan_rgb"]
                    if prgb is not None:
                        cdiff = np.abs(px_rgb - np.array(prgb, dtype=np.float32)).mean(axis=1)
                        if gf["is_colored_plan"]:
                            match = interior & (px_chroma >= 24.0) & (cdiff <= 55.0)
                            color_bonus[gi, match] = -80.0
                        elif gf["is_muted_gray"]:
                            match = (
                                interior & (px_chroma < 24.0) & (px_luma >= 155.0) & (cdiff <= 48.0)
                            )
                            color_bonus[gi, match] = -60.0
                total_cost = box_dists + color_bonus
                order_idx = np.argsort(total_cost, axis=0)
                best_gi = order_idx[0]
                second_gi = order_idx[1]
                margin = (
                    total_cost[second_gi, np.arange(len(ys_loc))]
                    - total_cost[best_gi, np.arange(len(ys_loc))]
                )
                seeds = np.zeros((ch, cw), dtype=np.uint16)
                confident = (margin >= 12.0) & (
                    interior | (box_dists[best_gi, np.arange(len(ys_loc))] <= 18.0)
                )
                grp_indices = [id_to_index[gobj["id"]] for gobj in grp]
                for gi, ridx in enumerate(grp_indices):
                    sel = confident & (best_gi == gi)
                    if sel.any():
                        seeds[ys_loc[sel], xs_loc[sel]] = ridx
                if all(np.any(seeds == ridx) for ridx in grp_indices):
                    nearest_s = ndimage.distance_transform_edt(
                        seeds == 0, return_indices=True, return_distances=False
                    )
                    sub_owner = np.zeros((ch, cw), dtype=np.uint16)
                    sub_owner[sub_mask] = seeds[nearest_s[0][sub_mask], nearest_s[1][sub_mask]]
                else:
                    sub_owner = np.zeros((ch, cw), dtype=np.uint16)
                    for gi, ridx in enumerate(grp_indices):
                        sel = best_gi == gi
                        if sel.any():
                            sub_owner[ys_loc[sel], xs_loc[sel]] = ridx
                counts_ok = all(
                    int(np.count_nonzero(sub_owner == ridx)) >= min_graphic_ink
                    for ridx in grp_indices
                )
                if counts_ok:
                    orig_owner_gid = idx_to_gid[int(trial_owner[cid])]
                    ink_counts[orig_owner_gid] -= int(comp_feats[cid]["area"])
                    for gobj, ridx in zip(grp, grp_indices, strict=False):
                        ink_counts[gobj["id"]] += int(np.count_nonzero(sub_owner == ridx))
                    pixel_splits[cid] = (cx, cy, cw, ch, sub_owner)

        for g in graphics:
            if ink_counts[g["id"]] < min_graphic_ink:
                return (
                    None,
                    None,
                    f"graphic {g['id']!r} received insufficient ink ({ink_counts[g['id']]} px)",
                )
        guard_err = _validate_graphic_assignment(trial_owner)
        if guard_err:
            return None, None, guard_err
        return trial_owner, pixel_splits, ""

    raw_bounds = {g["id"]: g["bounds"] for g in graphics}
    assigned_owner, assigned_splits, assign_reason = _assign_graphics_map(raw_bounds)
    if assigned_owner is None:
        # Global affine alignment fallback when the full graphic block shifted/scaled on the canvas.
        sig_boxes = []
        min_area = max(20, int(core.sum()) * 0.0005)
        for cid in range(1, num_labels):
            if cid in text_comp_ids:
                continue
            cx, cy, cw, ch, area = stats[cid]
            if area >= min_area:
                sig_boxes.append(
                    (
                        cx / width * 1000.0,
                        cy / height * 1000.0,
                        (cx + cw) / width * 1000.0,
                        (cy + ch) / height * 1000.0,
                    )
                )
        if sig_boxes:
            ax0, ay0 = min(b[0] for b in sig_boxes), min(b[1] for b in sig_boxes)
            ax1, ay1 = max(b[2] for b in sig_boxes), max(b[3] for b in sig_boxes)
            dx0 = min(float(g["bounds"]["x"]) for g in graphics)
            dy0 = min(float(g["bounds"]["y"]) for g in graphics)
            dx1 = max(float(g["bounds"]["x"] + g["bounds"]["width"]) for g in graphics)
            dy1 = max(float(g["bounds"]["y"] + g["bounds"]["height"]) for g in graphics)
            aw, ah, dw, dh = ax1 - ax0, ay1 - ay0, dx1 - dx0, dy1 - dy0
            if dw > 10.0 and dh > 10.0 and aw > 10.0 and ah > 10.0:
                sx, sy = aw / dw, ah / dh
                if 0.55 <= sx <= 1.85 and 0.55 <= sy <= 1.85:
                    aligned_bounds = {
                        g["id"]: {
                            "x": max(0.0, min(1000.0, ax0 + (float(g["bounds"]["x"]) - dx0) * sx)),
                            "y": max(0.0, min(1000.0, ay0 + (float(g["bounds"]["y"]) - dy0) * sy)),
                            "width": max(1.0, min(1000.0, float(g["bounds"]["width"]) * sx)),
                            "height": max(1.0, min(1000.0, float(g["bounds"]["height"]) * sy)),
                        }
                        for g in graphics
                    }
                    assigned_owner, assigned_splits, assign_reason = _assign_graphics_map(
                        aligned_bounds, min_graphic_ink=10
                    )
    if assigned_owner is None:
        return LocalInspectionResult(False, reason=assign_reason, ocr_available=False)

    owners = assigned_owner[labels]
    if assigned_splits:
        for cid, (cx, cy, cw, ch, sub_owner) in assigned_splits.items():
            sub_mask = labels[cy : cy + ch, cx : cx + cw] == cid
            owners[cy : cy + ch, cx : cx + cw][sub_mask] = sub_owner[sub_mask]
    dilation = math.ceil(8 * max(1, width / output_size[0], height / output_size[1]))
    nearest = _extend_fringe(owners, strong, dilation)
    used_caption_recovery = False
    paper_pixels = 0

    # Pre-snap tiny Lanczos resize ringing/edge speckles in memory BEFORE saving mask PNGs
    # so we write each mask PNG once and pass inspect_ownership() on the very first call (~3x faster).
    if (width, height) != tuple(output_size):
        out_content = source.content(output_size)
        covered = (
            np.asarray(
                Image.fromarray((owners > 0).astype(np.uint8) * 255).resize(
                    output_size, Image.Resampling.NEAREST
                )
            )
            > 127
        )
        unowned = out_content & ~covered
        unowned_count = int(unowned.sum())
        total_out_ink = int(out_content.sum())
        haze_budget = max(800, round(total_out_ink * 0.02))
        if unowned_count > haze_budget:
            haze = source.rgb(output_size)[unowned]
            if haze.min() >= 245:
                # Only paper is uncovered: all native ink was assigned above
                # and every newly visible channel is within ten levels of
                # white after Lanczos. Preserve the renderer's exact threshold.
                recovered = _recover_captioned_illustrations(
                    rgb, labels, stats, text_boxes_px, comp_owner, texts, graphics, id_to_index
                )
                if recovered is not None:
                    owners = recovered
                    used_caption_recovery = True
                elif (
                    not assigned_splits
                    and not _paired_captions(texts, graphics)
                    and _clear_graphic_anchors(graphics, id_to_index, comp_feats, assigned_owner)
                ):
                    # Extend the same partition as the native fringe. No
                    # assigned component or its antialiasing changes owner.
                    owners = owners[nearest[0], nearest[1]]
                    paper_pixels = unowned_count
            if extend_unresolved_paper and not (paper_pixels or used_caption_recovery):
                # Only after the last selector. Keep the existing assignment
                # of all native ink. Carry it across remaining paper so newly
                # visible Lanczos fringes inherit their nearest cue.
                owners = owners[nearest[0], nearest[1]]
                paper_pixels = unowned_count
            if not (paper_pixels or used_caption_recovery):
                return LocalInspectionResult(
                    False,
                    reason="Unresolved ownership after image scaling",
                    metrics={"unresolved_text_layout": True},
                )
        elif unowned_count and covered.any():
            unowned_dilated = ndimage.binary_dilation(unowned, iterations=2)
            unowned_src = (
                np.asarray(
                    Image.fromarray(unowned_dilated.astype(np.uint8) * 255).resize(
                        (width, height), Image.Resampling.BILINEAR
                    )
                )
                > 0
            )
            patch_mask = (owners == 0) & unowned_src
            owners[patch_mask] = owners[nearest[0][patch_mask], nearest[1][patch_mask]]

    mask_dir = work / f"{tag}-local-masks"
    mask_dir.mkdir(parents=True, exist_ok=True)
    regions: list[dict] = []
    for idx, reg in enumerate(all_regions, 1):
        mask_path = mask_dir / f"{reg['id']}.png"
        Image.fromarray((owners == idx).astype(np.uint8) * 255).save(mask_path, compress_level=1)
        regions.append({**reg, "mask": str(mask_path.resolve())})

    try:
        renderer, checks = inspect_ownership(image, regions, work, output_size)
    except ImageSceneError as exc:
        if "source-ink pixels have no semantic region" not in str(exc):
            return LocalInspectionResult(
                False, reason=f"local ownership check failed: {exc}", ocr_available=False
            )
        out_content = source.content(output_size)
        covered = np.zeros(out_content.shape, dtype=bool)
        for reg in regions:
            covered |= pixel_cache.mask(reg["mask"], output_size) > 127
        unowned = out_content & ~covered
        unowned_count = int(unowned.sum())
        total_out_ink = int(out_content.sum())
        if not (0 < unowned_count <= max(800, round(total_out_ink * 0.02)) and covered.any()):
            return LocalInspectionResult(
                False, reason=f"local ownership check failed: {exc}", ocr_available=False
            )
        unowned_dilated = ndimage.binary_dilation(unowned, iterations=2)
        unowned_src = (
            np.asarray(
                Image.fromarray(unowned_dilated.astype(np.uint8) * 255).resize(
                    (width, height), Image.Resampling.BILINEAR
                )
            )
            > 0
        )
        patch_mask = (owners == 0) & unowned_src
        owners[patch_mask] = owners[nearest[0][patch_mask], nearest[1][patch_mask]]
        for idx, reg in enumerate(regions, 1):
            Image.fromarray((owners == idx).astype(np.uint8) * 255).save(
                reg["mask"], compress_level=1
            )
        try:
            renderer, checks = inspect_ownership(image, regions, work, output_size)
        except ImageSceneError as exc2:
            return LocalInspectionResult(
                False, reason=f"local ownership check failed: {exc2}", ocr_available=False
            )

    # A plausible run of unused glyphs needs checking even if the graphics
    # mapper managed to assign its pixels to a nearby illustration.
    unassigned_text = sum(
        1
        for line in lines
        if line["count"] >= 3
        and line["nh"] >= 12
        and line["nw"] > line["nh"]
        and not text_comp_ids.intersection(line["cids"])
    )
    return LocalInspectionResult(
        passed=True,
        regions=regions,
        blockers=[],
        heading_error=None,
        reason="ok",
        ocr_available=False,
        has_contacts=False,
        verified=(renderer, checks),
        metrics={
            "checks": checks,
            "text_clusters": len(lines),
            "components": num_labels - 1,
            "used_caption_recovery": used_caption_recovery,
            "paper_pixels": paper_pixels,
            "unassigned_text_lines": unassigned_text,
        },
    )
