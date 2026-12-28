"""Whiteboard stroke and fill tracer for ImageSceneRenderer."""

import math

import cv2
import numpy as np
from scipy import ndimage
from skimage.morphology import skeletonize

from .component_ordering import (
    attach_trailing_dots,
    order_text_components,
    sort_components_layered,
    sort_components_reading_order,
)
from .fill_painters import (
    brush_strokes_timing,
    contour_timing,
    legacy_sweep_timing,
    simple_timing,
)
from .skeleton_paths import (
    bfs_skeleton,
    build_line_art_strokes,
    extract_skeleton_paths,
    skeleton_degree,
    stroke_progress,
)


class Animator:
    def __init__(
        self,
        fade_duration: float = 0.12,
        fill_depth_threshold: float = 12.0,
        min_fill_area: int = 200,
        outline_time_fraction: float = 0.35,
        fill_perimeter_area_threshold: float = 0.15,
        large_fill_area: int = 3000,
        large_fill_depth_factor: float = 0.5,
        large_fill_solidity_min: float = 0.25,
        fill_angle: float = -30.0,
        fill_angle_variance: float = 7.0,
        fill_brush_width: float = 34.0,
        fill_duration_scale: float = 1.00,
        max_fill_duration: float = 3.0,
        brush_fill_min_probability: float = 0.10,
        brush_fill_max_probability: float = 0.90,
        brush_fill_curve_center: float = 0.7,
        brush_fill_curve_steepness: float = 8.0,
        brush_fill_curve_min_area: int = 2000,
        brush_fill_curve_max_area: int = 30000,
        legacy_fill_angle: float = 30.0,
        dense_line_art_min_area: int = 500,
        dense_line_art_min_skeleton: int = 60,
        dense_line_art_min_junctions: int = 1,
        dense_line_art_min_endpoints: int = 4,
    ):
        self.fade_duration = fade_duration
        self.fill_depth_threshold = fill_depth_threshold
        self.min_fill_area = min_fill_area
        self.outline_fraction = outline_time_fraction
        self.fill_perimeter_area_threshold = fill_perimeter_area_threshold
        self.large_fill_area = large_fill_area
        self.large_fill_depth_factor = large_fill_depth_factor
        self.large_fill_solidity_min = large_fill_solidity_min
        self.fill_angle = fill_angle
        self.fill_angle_variance = fill_angle_variance
        self.fill_brush_width = fill_brush_width
        self.fill_duration_scale = fill_duration_scale
        self.max_fill_duration = max_fill_duration
        self.brush_fill_min_probability = brush_fill_min_probability
        self.brush_fill_max_probability = brush_fill_max_probability
        self.brush_fill_curve_center = brush_fill_curve_center
        self.brush_fill_curve_steepness = brush_fill_curve_steepness
        self.brush_fill_curve_min_area = int(brush_fill_curve_min_area)
        self.brush_fill_curve_max_area = int(brush_fill_curve_max_area)
        self.legacy_fill_angle = legacy_fill_angle
        self.dense_line_art_min_area = dense_line_art_min_area
        self.dense_line_art_min_skeleton = dense_line_art_min_skeleton
        self.dense_line_art_min_junctions = dense_line_art_min_junctions
        self.dense_line_art_min_endpoints = dense_line_art_min_endpoints

    _sort_components_layered = staticmethod(sort_components_layered)
    _sort_components_reading_order = staticmethod(sort_components_reading_order)
    _attach_trailing_dots = staticmethod(attach_trailing_dots)
    _order_text_components = staticmethod(order_text_components)

    _simple_timing = staticmethod(simple_timing)
    _contour_timing = staticmethod(contour_timing)

    _bfs_skeleton = staticmethod(bfs_skeleton)
    _skeleton_degree = staticmethod(skeleton_degree)
    _extract_skeleton_paths = staticmethod(extract_skeleton_paths)
    _build_line_art_strokes = staticmethod(build_line_art_strokes)
    _stroke_progress = staticmethod(stroke_progress)

    def fill_legacy_sweep_timing(self, interior, start, dur, **_):
        return legacy_sweep_timing(interior, start, dur, angle=self.legacy_fill_angle)

    def fill_strokes_timing(self, interior, start, dur, **_):
        return brush_strokes_timing(
            interior,
            start,
            dur,
            fill_angle=self.fill_angle,
            angle_variance=self.fill_angle_variance,
            brush_width=self.fill_brush_width,
        )

    @staticmethod
    def schedule_components_fitted(
        components: list,
        duration: float,
        start: float = 0.0,
    ) -> list:
        """Fit every child mask inside its semantic parent's exact budget."""
        if not components:
            return []
        weights = [np.sqrt(max(comp["area"], 1)) for comp in components]
        total_weight = sum(weights) or 1.0
        schedule = []
        cursor = start
        for comp, weight in zip(components, weights, strict=True):
            child_duration = duration * weight / total_weight
            schedule.append((comp, cursor, child_duration))
            cursor += child_duration
        return schedule

    def order_item_components(self, items: list) -> list:
        """Order one item's components the way a hand draws: the object's
        strokes and fills first, its text last."""
        if not items:
            return []
        overlays = [c for c in items if c.get("_is_overlay")]
        base = [c for c in items if not c.get("is_text") and not c.get("_is_overlay")]
        text = [c for c in items if c.get("is_text") and not c.get("_is_overlay")]
        ordered = self._sort_components_reading_order(base) if base else []
        if text:
            ordered.extend(self._sort_components_reading_order(text))
        if overlays:
            ordered.extend(self._sort_components_reading_order(overlays))
        return self._attach_trailing_dots(ordered)

    def build_connected_components(
        self, mask: np.ndarray, min_area: int = 1, is_text_override: bool = False, *, cropped=False
    ) -> list:
        """Keep canvas coordinates for ordering, optionally storing only each ink crop."""
        labeled, n_labels = ndimage.label(mask)
        if n_labels == 0:
            return []

        objects = ndimage.find_objects(labeled)
        shape = mask.shape
        components = []
        for i, sl in enumerate(objects, 1):
            if sl is None:
                continue
            sub_local = labeled[sl] == i
            area = int(np.count_nonzero(sub_local))
            if area < min_area:
                continue
            if cropped:
                sub_mask = sub_local
            else:
                sub_mask = np.zeros(shape, dtype=bool)
                sub_mask[sl] = sub_local
            comp = self.build_component(sub_mask, area, is_text_override=is_text_override)
            if comp:
                if cropped:
                    y, x = sl
                    comp.update(
                        top=y.start,
                        bottom=y.stop - 1,
                        left=x.start,
                        right=x.stop - 1,
                        skel_start=(y.start, x.start),
                        canvas_shape=shape,
                    )
                components.append(comp)
        return components

    def build_component(
        self,
        mask: np.ndarray,
        area: int,
        is_text_override: bool = False,
        force_fill: bool = False,
    ) -> dict | None:
        left, top, width, height = cv2.boundingRect(mask.view(np.uint8))
        bottom, right = top + height - 1, left + width - 1

        crop = mask[top : bottom + 1, left : right + 1]
        crop_u8 = crop.view(np.uint8)

        if is_text_override:
            close_k = np.ones((3, 3), np.uint8)
            solid_crop = cv2.morphologyEx(crop_u8, cv2.MORPH_CLOSE, close_k, iterations=1)
        else:
            close_k = np.ones((9, 9), np.uint8)
            solid_crop = cv2.morphologyEx(crop_u8, cv2.MORPH_CLOSE, close_k, iterations=2)

        h, w = mask.shape
        solid_mask = np.zeros((h, w), dtype=bool)
        solid_mask[top : bottom + 1, left : right + 1] = solid_crop > 0

        # A tight component crop can contain no background pixels (for
        # example, a straight marker capsule filling its bbox). EDT then
        # measures toward an arbitrary array edge and reports a depth close
        # to the component's length instead of half its stroke width. Supply
        # an explicit background border so thickness is measured correctly.
        padded = cv2.copyMakeBorder(crop_u8, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
        depth = cv2.distanceTransform(padded, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
        # Squared pixel distances are integers. Restore the exact root after
        # OpenCV's float32 pass so threshold decisions match the float64 EDT.
        max_depth = math.sqrt(round(float(depth.max()) ** 2))

        cnts, _ = cv2.findContours(crop_u8, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
        perim = sum(cv2.arcLength(c, True) for c in cnts) if cnts else 0.0
        pa_ratio = perim / max(area, 1)

        bbox_area = max((bottom - top + 1) * (right - left + 1), 1)
        solidity = area / bbox_area

        if force_fill:
            is_fill = True
        else:
            is_fill = (
                not is_text_override
                and area >= self.min_fill_area
                and (
                    (
                        max_depth > self.fill_depth_threshold
                        and pa_ratio < self.fill_perimeter_area_threshold
                    )
                    or (
                        area >= self.large_fill_area
                        and max_depth > self.fill_depth_threshold * self.large_fill_depth_factor
                        and solidity > self.large_fill_solidity_min
                    )
                )
            )

        return {
            "mask": mask,
            "skeleton": None,  # deferred to trace_stroke (lazy)
            "skel_len": area if is_fill else 0,
            "skel_start": (top, left),
            "max_depth": max_depth,
            "is_fill": is_fill,
            "is_text": is_text_override,
            "solid_mask": solid_mask,
            "top": top,
            "bottom": bottom,
            "left": left,
            "right": right,
            "area": area,
        }

    # ==============================================================
    # STROKE animation
    # ==============================================================

    def trace_component(self, comp: dict, start: float, dur: float) -> np.ndarray:
        # Labels are read, not drawn: every pixel appears on the cue's first
        # frame. The encoder's instant_mask also bypasses its graphic fade.
        if comp.get("is_text"):
            timing = np.full(comp["mask"].shape, np.inf, dtype=np.float32)
            timing[comp["mask"]] = start
            return timing
        if comp.get("_sub_components"):
            return self.trace_component_group(comp, start, dur)
        if comp["is_fill"]:
            if self.is_marker_stroke(comp):
                marker = dict(comp)
                marker["is_fill"] = False
                return self.trace_stroke(marker, start, dur)
            return self.trace_filled(comp, start, dur)
        return self.trace_stroke(comp, start, dur)

    @staticmethod
    def is_marker_stroke(comp: dict) -> bool:
        """Distinguish a thick pen mark from a genuinely solid shape."""
        width = max(comp["right"] - comp["left"] + 1, 1)
        height = max(comp["bottom"] - comp["top"] + 1, 1)
        bbox_area = width * height
        short_side = min(width, height)
        long_side = max(width, height)
        fill_ratio = comp["area"] / max(bbox_area, 1)
        max_depth = comp.get("max_depth", short_side)
        elongated = long_side >= short_side * 3.5 and max_depth <= short_side * 0.60
        sparse_branched = fill_ratio <= 0.45 and max_depth <= long_side * 0.18
        return short_side >= 16 and (elongated or sparse_branched)

    def trace_stroke(self, comp: dict, start: float, dur: float) -> np.ndarray:
        mask = comp["mask"]
        skeleton = comp["skeleton"]
        skel_start = comp["skel_start"]
        h, w = mask.shape
        timing = np.full((h, w), np.inf, dtype=np.float32)

        top, bottom, left, right = comp["top"], comp["bottom"], comp["left"], comp["right"]
        pad = 2
        ct, cb = max(0, top - pad), min(h, bottom + 1 + pad)
        cl, cr = max(0, left - pad), min(w, right + 1 + pad)

        mask_crop = mask[ct:cb, cl:cr]
        ys_c, xs_c = np.where(mask_crop)
        if len(ys_c) == 0:
            return timing
        if len(ys_c) <= 2:
            timing[ys_c + ct, xs_c + cl] = start
            return timing

        # Lazy skeleton computation
        skel_crop = skeleton[ct:cb, cl:cr] if skeleton is not None else None
        if skeleton is None and not comp["is_fill"]:
            crop = mask[top : bottom + 1, left : right + 1]
            try:
                core = skeletonize(crop)
            except Exception:
                core = np.zeros_like(crop)
            if core.any():
                skel_crop = np.zeros_like(mask_crop)
                skel_crop[top - ct : bottom + 1 - ct, left - cl : right + 1 - cl] = core
                sy, sx = np.where(core)
                d = sy**2 + sx**2
                b = int(np.argmin(d))
                skel_start = (int(sy[b]) + top, int(sx[b]) + left)

        if skel_crop is None or not skel_crop.any():
            return self._simple_timing(mask, skel_start, start, dur)

        degree = self._skeleton_degree(skel_crop)
        endpoints = skel_crop & (degree == 1)
        if endpoints.any():
            # The first true pixel in row-major order is the top-left endpoint.
            first = endpoints.argmax()
        else:
            # A closed mark needs one front travelling around the contour.
            if int(degree[skel_crop].max()) <= 2:
                return self._contour_timing(mask, mask, start, dur)
            first = skel_crop.argmax()
        skel_start_c = divmod(int(first), skel_crop.shape[1])

        if self.is_dense_line_art(comp, skel_crop, degree):
            dense_timing = self.trace_dense_line_art(mask_crop, skel_crop, start, dur)
            if dense_timing is not None:
                timing[ys_c + ct, xs_c + cl] = dense_timing[ys_c, xs_c]
                return timing

        skel_dists_c = self._bfs_skeleton(skel_crop, skel_start_c)
        valid = skel_dists_c < np.inf
        if not valid.any():
            return self._simple_timing(mask, skel_start, start, dur)

        max_sd = max(skel_dists_c[valid].max(), 1)
        nearest_c = ndimage.distance_transform_edt(
            ~skel_crop, return_distances=False, return_indices=True
        )

        nys, nxs = nearest_c[0, ys_c, xs_c], nearest_c[1, ys_c, xs_c]
        if not np.all(valid[nys, nxs]):
            return self._simple_timing(mask, skel_start, start, dur)
        d2s = np.sqrt((ys_c - nys) ** 2 + (xs_c - nxs) ** 2)
        prog = np.clip(
            skel_dists_c[nys, nxs] / max_sd + (d2s / max(d2s.max(), 1)) * 0.02,
            0,
            1,
        )
        timing[ys_c + ct, xs_c + cl] = start + prog * dur
        return timing

    def is_dense_line_art(
        self, comp: dict, skel_crop: np.ndarray, degree: np.ndarray | None = None
    ) -> bool:
        if comp.get("is_fill"):
            return False

        skel_count = int(skel_crop.sum())
        if skel_count < 4:
            return False

        if degree is None:
            degree = self._skeleton_degree(skel_crop)
        junction_mask = skel_crop & (degree >= 3)
        if self.dense_line_art_min_junctions == 1:
            junction_count = int(junction_mask.any())
        else:
            _, junction_count = ndimage.label(junction_mask)

        # BFS reveals every outgoing arm at once after reaching a junction,
        # which creates a pinwheel/starburst. Always reconstruct continuous
        # paths for a genuine junction, including small and text-classified
        # strokes. The area thresholds remain useful for endpoint-heavy line
        # art without an explicitly detected junction.
        if junction_count >= self.dense_line_art_min_junctions:
            return True
        if comp.get("is_text"):
            return False
        if comp["area"] < self.dense_line_art_min_area:
            return False
        if skel_count < self.dense_line_art_min_skeleton:
            return False
        endpoint_count = np.count_nonzero(skel_crop & (degree == 1))
        return endpoint_count >= self.dense_line_art_min_endpoints

    def trace_dense_line_art(
        self,
        mask_crop: np.ndarray,
        skel_crop: np.ndarray,
        start: float,
        dur: float,
    ) -> np.ndarray | None:
        paths = self._extract_skeleton_paths(skel_crop)
        if not paths:
            return None

        strokes = self._build_line_art_strokes(paths, skel_crop)
        if not strokes:
            return None

        h, w = mask_crop.shape
        skel_timing = np.full((h, w), np.inf, dtype=np.float32)
        total_weight = sum(max(float(s["weight"]), 1.0) for s in strokes)
        t = start

        for stroke in strokes:
            coords = stroke["coords"]
            if coords.size == 0:
                continue

            sd = dur * max(float(stroke["weight"]), 1.0) / max(total_weight, 1.0)
            ys = coords[:, 0].astype(np.int32)
            xs = coords[:, 1].astype(np.int32)
            progress = self._stroke_progress(stroke, coords)
            times = np.clip(t + progress * sd, start, start + dur).astype(np.float32)
            skel_timing[ys, xs] = np.minimum(skel_timing[ys, xs], times)
            t += sd

        assigned = np.isfinite(skel_timing) & skel_crop
        if not assigned.any():
            return None

        missing = skel_crop & ~assigned
        if missing.any():
            near_assigned = ndimage.distance_transform_edt(
                ~assigned, return_distances=False, return_indices=True
            )
            ys_m, xs_m = np.where(missing)
            skel_timing[ys_m, xs_m] = skel_timing[
                near_assigned[0, ys_m, xs_m], near_assigned[1, ys_m, xs_m]
            ]

        timing = np.full((h, w), np.inf, dtype=np.float32)
        ys, xs = np.where(mask_crop)
        if len(ys) == 0:
            return timing

        spread = min(dur * 0.025, self.fade_duration * 0.5)
        nearest = ndimage.distance_transform_edt(
            ~skel_crop, return_distances=False, return_indices=True
        )
        base = skel_timing[nearest[0, ys, xs], nearest[1, ys, xs]]
        if not np.isfinite(base).all():
            return None

        # A zero fade needs only the nearest skeleton index. With a fade,
        # evaluate distances only for the actual ink pixels.
        if spread:
            d2s = np.sqrt((ys - nearest[0, ys, xs]) ** 2 + (xs - nearest[1, ys, xs]) ** 2)
            base = base + (d2s / max(float(d2s.max()), 1.0)) * spread
        timing[ys, xs] = np.clip(base, start, start + dur)
        return timing

    def trace_component_group(self, comp: dict, start: float, dur: float) -> np.ndarray:
        subs = comp.get("_sub_components")
        if not subs or len(subs) <= 1:
            return self.trace_component(
                {k: v for k, v in comp.items() if k != "_sub_components"}, start, dur
            )

        h, w = comp["mask"].shape
        timing = np.full((h, w), np.inf, dtype=np.float32)

        if comp.get("_multicolor_fill"):
            ordered = list(subs)
            weights = [np.sqrt(s["area"]) for s in ordered]
        elif comp.get("is_text"):
            ordered = self._order_text_components(subs)
            weights = [s["area"] for s in ordered]
        else:
            ordered = self._sort_components_layered(list(subs))
            weights = [np.sqrt(s["area"]) for s in ordered]

        total_a = sum(weights)
        t = start
        for sub, weight in zip(ordered, weights, strict=True):
            sd = dur * weight / max(total_a, 1)
            st = self.trace_component(sub, t, sd)
            sl = (slice(sub["top"], sub["bottom"] + 1), slice(sub["left"], sub["right"] + 1))
            mask_crop = sub["mask"][sl]
            timing[sl][mask_crop] = st[sl][mask_crop]
            t += sd
        return timing

    # ==============================================================
    # FILL animation
    # ==============================================================

    def trace_filled(self, comp: dict, start: float, dur: float) -> np.ndarray:
        mask = comp["mask"]
        solid = comp["solid_mask"]
        h, w = mask.shape

        kern = np.ones((4, 4), np.uint8)
        eroded = cv2.erode(solid.astype(np.uint8), kern, iterations=4)

        boundary = mask & (solid & (eroded == 0))
        interior = mask & (solid & (eroded > 0))

        if not interior.any():
            return self.trace_stroke(comp, start, dur)

        boundary_pixels = int(np.count_nonzero(boundary))
        interior_pixels = int(np.count_nonzero(interior))
        outline_fraction = min(
            self.outline_fraction,
            boundary_pixels / max(boundary_pixels + interior_pixels, 1),
        )

        ol_dur = dur * outline_fraction
        fi_dur = dur * (1 - outline_fraction)
        fi_start = start + ol_dur

        ol_t = self._contour_timing(boundary, solid, start, ol_dur)
        fi_t = self.mixed_fill_timing(comp, interior, fi_start, fi_dur)

        timing = np.full((h, w), np.inf, dtype=np.float32)
        timing = np.where(boundary, ol_t, timing)
        timing = np.where(interior, fi_t, timing)
        return timing

    def mixed_fill_timing(self, comp: dict, interior, start: float, dur: float) -> np.ndarray:
        """Choose legacy or brush fill deterministically, weighted by object size.

        Probability follows an S-curve in size_progress so small/medium shapes
        almost always get the legacy sweep and only larger shapes cross over to
        the brush fill. The curve's midpoint is `brush_fill_curve_center` and
        its steepness is `brush_fill_curve_steepness`.
        """
        area = max(int(comp.get("area", int(np.count_nonzero(interior)))), 1)
        curve_lo = float(self.brush_fill_curve_min_area)
        curve_hi = float(self.brush_fill_curve_max_area)
        size_span = max(curve_hi - curve_lo, 1.0)
        size_progress = np.clip((area - curve_lo) / size_span, 0.0, 1.0)

        min_prob = float(np.clip(self.brush_fill_min_probability, 0.0, 1.0))
        max_prob = float(np.clip(self.brush_fill_max_probability, 0.0, 1.0))
        if max_prob < min_prob:
            min_prob, max_prob = max_prob, min_prob

        center = float(np.clip(self.brush_fill_curve_center, 0.0, 1.0))
        steepness = max(float(self.brush_fill_curve_steepness), 1e-3)
        # Normalised sigmoid: maps size_progress=0 to ~0 and size_progress=1 to ~1
        # with the inflection point at `center`. Renormalised so the endpoints
        # actually hit 0 and 1 even when `center` is off-centre.
        s_lo = 1.0 / (1.0 + np.exp(steepness * center))
        s_hi = 1.0 / (1.0 + np.exp(-steepness * (1.0 - center)))
        s_raw = 1.0 / (1.0 + np.exp(-steepness * (size_progress - center)))
        s_norm = (s_raw - s_lo) / max(s_hi - s_lo, 1e-9)
        s_norm = float(np.clip(s_norm, 0.0, 1.0))
        brush_probability = min_prob + s_norm * (max_prob - min_prob)

        seed = (
            int(comp.get("top", 0)) * 73856093
            ^ int(comp.get("bottom", 0)) * 19349663
            ^ int(comp.get("left", 0)) * 83492791
            ^ int(comp.get("right", 0)) * 2654435761
            ^ area * 97531
            ^ 0x9E3779B9
        ) & 0xFFFFFFFF
        rng = np.random.RandomState(seed)

        if rng.rand() < brush_probability:
            return self.fill_strokes_timing(interior, start, dur)
        return self.fill_legacy_sweep_timing(interior, start, dur)
