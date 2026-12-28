"""Reveal one complete, immutable scene image at narration-aligned cues.

Each region owns a set of pixels on the source canvas. A stroke trace
determines the frame when each pixel first becomes visible. Labels appear
in a single frame. All colors and coordinates come from the same image.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from itertools import repeat
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

import cv2
import numpy as np
import PIL
import scipy
import skimage
from PIL import Image
from scipy import ndimage

from .engine import Animator
from .pixel_cache import board, mask_image
from .trace_cache import TraceCache

RENDERER_VERSION = 5
BACKGROUND_THRESHOLD = 250


def darkest_channel(rgb: np.ndarray) -> np.ndarray:
    """Exact RGB minimum without a per-pixel reduction over a three-value axis."""
    return np.minimum(np.minimum(rgb[..., 0], rgb[..., 1]), rgb[..., 2])


def source_content(rgb: np.ndarray) -> np.ndarray:
    """Strong ink plus its nonwhite two-pixel, four-connected antialias fringe."""
    minimum = darkest_channel(rgb)
    strong = minimum < BACKGROUND_THRESHOLD
    cross = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    near = cv2.dilate(
        strong.view(np.uint8), cross, iterations=2, borderType=cv2.BORDER_CONSTANT, borderValue=0
    )
    return strong | (near.view(bool) & (minimum < 255))


def _scheduled_components(animator: Animator, mask: np.ndarray, threshold: int) -> list:
    """Apply Animator's area cutoff before allocating masks and stroke metadata.

    Keep the original all-small fallback. Excluded antialias specks are still
    assigned their nearest scheduled ink timing by the caller.
    """
    return animator.build_connected_components(
        mask, min_area=threshold, cropped=True
    ) or animator.build_connected_components(mask, min_area=1, cropped=True)


def _bounds(component: dict) -> tuple[slice, slice]:
    return (
        slice(component["top"], component["bottom"] + 1),
        slice(component["left"], component["right"] + 1),
    )


def _canvas_mask(component: dict, key: str = "mask") -> np.ndarray:
    if component[key].shape == component["canvas_shape"]:
        return component[key]
    mask = np.zeros(component["canvas_shape"], dtype=bool)
    mask[_bounds(component)] = component[key]
    return mask


def _trace_crop(animator: Animator, component: dict, start: float, duration: float) -> np.ndarray:
    """Preserve absolute fill seeds and canvas-edge erosion. Only strokes are local."""
    if component["is_fill"] and not animator.is_marker_stroke(component):
        full = dict(
            component,
            mask=_canvas_mask(component),
            solid_mask=_canvas_mask(component, "solid_mask"),
        )
        return animator.trace_component(full, start, duration)[_bounds(component)]
    height, width = component["mask"].shape
    local = dict(
        component,
        top=0,
        bottom=height - 1,
        left=0,
        right=width - 1,
        skel_start=(0, 0),
        is_fill=False,
    )
    return animator.trace_stroke(local, start, duration)


def _outline_ink(mask: np.ndarray, rgb: np.ndarray) -> np.ndarray | None:
    """Classify the marker outline before allocating stroke and fill timing maps."""
    # The weighted sum can reach 255000. Promote only the weighted result.
    luma = (rgb @ np.array([299, 587, 114], dtype=np.int32)) // 1000
    brightest = np.maximum(np.maximum(rgb[..., 0], rgb[..., 1]), rgb[..., 2])
    chroma = brightest - darkest_channel(rgb)
    dark_core = mask & (luma < 115) & (chroma < 52)
    if not dark_core.any():
        return None
    # Attach background-facing neutral antialias fringe and dark transition
    # edges to ink, leaving pastel and light interiors cleanly in the fill.
    cross = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    near_bg = cv2.dilate((~mask).view(np.uint8), cross).view(bool)
    dark_dil = cv2.dilate(dark_core.view(np.uint8), cross).view(bool)
    return dark_core | (dark_dil & mask & (chroma < 42) & (near_bg | (luma < 155)))


def _inherit_timing(timing: np.ndarray, mask: np.ndarray, fallback: float = np.inf) -> None:
    """Assign tiny antialias specks to their closest scheduled pixels in this phase."""
    assigned = mask & np.isfinite(timing)
    missing = mask & ~assigned
    if not missing.any():
        return
    if not assigned.any():
        timing[missing] = fallback
        return
    nearest = ndimage.distance_transform_edt(~assigned, return_distances=False, return_indices=True)
    ys, xs = np.where(missing)
    timing[ys, xs] = timing[nearest[0, ys, xs], nearest[1, ys, xs]]


def _trace_component_two_phase(
    animator: Animator,
    component: dict,
    rgb_local: np.ndarray,
    component_start: float,
    duration: float,
    *,
    order_ltr: bool = False,
) -> np.ndarray:
    """Trace an outlined colored graphic in two whiteboard phases:
    1) Dark marker outlines (outer perimeter + internal linework) sketch first.
    2) Flat pastel interior fills sweep/flood smoothly inside the finished outline.

    Every pixel keeps its exact original source position and RGB color. Monochrome
    strokes and unoutlined shapes fall back cleanly to standard Animator tracing.
    """
    cm = component["mask"]
    sl = _bounds(component)
    total_pixels = component["area"]
    if total_pixels < 96 or duration <= 1e-6:
        return _trace_crop(animator, component, component_start, duration)

    ink_crop = _outline_ink(cm, rgb_local[sl])
    if ink_crop is None:
        return _trace_crop(animator, component, component_start, duration)

    ink_pixels = np.count_nonzero(ink_crop)
    fill_pixels = total_pixels - ink_pixels
    ink_ratio = ink_pixels / total_pixels
    fill_ratio = fill_pixels / total_pixels
    if ink_pixels < 32 or fill_pixels < 64 or not (0.05 <= ink_ratio <= 0.88) or fill_ratio < 0.08:
        return _trace_crop(animator, component, component_start, duration)

    outline_share = float(np.clip(0.58 + 0.14 * ink_ratio, 0.60, 0.68))
    outline_dur = duration * outline_share
    fill_start = component_start + outline_dur
    fill_dur = max(duration - outline_dur, 1e-6)
    comp_end = component_start + duration

    crop_timing = np.full(cm.shape, np.inf, dtype=np.float32)

    # Phase 1: sketch dark ink outlines (outer perimeter + internal linework).
    main_ink = _scheduled_components(animator, ink_crop, 16)
    if not main_ink:
        return _trace_crop(animator, component, component_start, duration)
    if order_ltr:
        main_ink.sort(key=lambda c: (c["left"], c["top"]))
    else:
        main_ink = animator.order_item_components(main_ink)
    for part, p_start, p_dur in animator.schedule_components_fitted(
        main_ink, outline_dur, start=component_start
    ):
        traced = _trace_crop(animator, part, p_start, p_dur)
        area = _bounds(part)
        pm = part["mask"]
        crop_timing[area][pm] = np.clip(traced[pm], component_start, fill_start)
    _inherit_timing(crop_timing, ink_crop, fill_start)

    # Phase 2: sweep/flood flat pastel fills smoothly inside the completed outline.
    fill_crop = cm & ~ink_crop
    main_fills = _scheduled_components(animator, fill_crop, 20)
    if order_ltr:
        main_fills.sort(key=lambda c: (c["left"], c["top"]))
    else:
        main_fills = animator.order_item_components(main_fills)

    for sub, p_start, p_dur in animator.schedule_components_fitted(
        main_fills, fill_dur, start=fill_start
    ):
        area = _bounds(sub)
        sm = sub["mask"]
        sw = max(sub["right"] - sub["left"] + 1, 1)
        sh = max(sub["bottom"] - sub["top"] + 1, 1)
        aspect = max(sw, sh) / max(min(sw, sh), 1)
        fill_density = sub["area"] / max(sw * sh, 1)
        is_thin_colored_stroke = (
            not sub["is_fill"]
            and sub.get("max_depth", 0.0) <= 5.0
            and aspect >= 2.2
            and fill_density < 0.45
        )
        if is_thin_colored_stroke or animator.is_marker_stroke(sub):
            traced = _trace_crop(animator, sub, p_start, p_dur)
        elif sub["area"] >= 18000:
            # Brush seeds depend on absolute positions. Only legacy sweeps
            # use relative coordinates and can run on the tight crop.
            traced = animator.mixed_fill_timing(sub, _canvas_mask(sub), p_start, p_dur)[area]
        else:
            traced = animator.fill_legacy_sweep_timing(sm, p_start, p_dur)
        crop_timing[area][sm] = np.clip(traced[sm], fill_start, comp_end)

    _inherit_timing(crop_timing, fill_crop, comp_end)

    if not np.isfinite(crop_timing[cm]).all():
        return _trace_crop(animator, component, component_start, duration)

    crop_timing[cm] = np.clip(crop_timing[cm], component_start, comp_end)
    return crop_timing


class ImageSceneError(ValueError):
    """The source image cannot be revealed without guessing pixel ownership."""


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# A warm process keeps the engine it imported. Bind its traces to that
# implementation even if another release replaces files before it drains.
_ENGINE_CODE = {
    name: _sha(Path(__file__).with_name(name))
    for name in (
        "image_scene.py",
        "trace_cache.py",
        "pixel_cache.py",
        "engine.py",
        "fill_painters.py",
        "skeleton_paths.py",
        "component_ordering.py",
    )
}


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _timing_digest(cache_key: str, timing: np.ndarray) -> str:
    digest = hashlib.sha256(bytes.fromhex(cache_key))
    digest.update(timing)
    return digest.hexdigest()


def _staged(base: Path, filename: str) -> Path:
    candidate = (base / filename).resolve()
    if not candidate.is_relative_to(base) or not candidate.is_file():
        raise ImageSceneError("Missing or unconfined scene input.")
    return candidate


def _eligible_ink(local: np.ndarray, rgb_local: np.ndarray) -> np.ndarray:
    # Faint paper grain is part of the exact source, but tracing hundreds of
    # near-white islands before the first visible stroke wastes the spoken cue.
    # Keep each visible component intact, including its antialiased edges.
    # Unscheduled paper inherits the nearest stroke below. A pale-only graphic
    # still gets its own normal trace.
    minimum = darkest_channel(rgb_local)
    # Pale cyan ringing can have one low channel yet look like white
    # paper in video. Use perceived contrast, retaining saturated ink
    # such as bright yellow that is light in grayscale.
    gray = cv2.cvtColor(rgb_local, cv2.COLOR_RGB2GRAY)
    visible = local & ((gray < 224) | (minimum < 180))
    if visible.any() and not np.array_equal(visible, local):
        labels, count = ndimage.label(local)
        keep = np.zeros(count + 1, dtype=bool)
        keep[labels[visible]] = True
        return keep[labels]
    return local


def _trace_progress(
    rid: str,
    local: np.ndarray,
    rgb_local: np.ndarray,
    order_ltr: bool,
    cancelled: Callable[[], bool] | None,
) -> np.ndarray | None:
    """Compute outline and fill progress before rounding to the cue's frame range."""
    animator = Animator(fade_duration=0, outline_time_fraction=0.58)
    eligible = _eligible_ink(local, rgb_local)
    main_components = _scheduled_components(animator, eligible, 16)
    if order_ltr:
        main_components.sort(key=lambda c: (c["left"], c["top"]))
    else:
        main_components = animator.order_item_components(main_components)
    schedule = animator.schedule_components_fitted(main_components, 1.0)
    progress = np.full(local.shape, np.inf, dtype=np.float32)
    for component, component_start, duration in schedule:
        if cancelled and cancelled():
            return None
        traced = _trace_component_two_phase(
            animator,
            component,
            rgb_local,
            component_start,
            duration,
            order_ltr=order_ltr,
        )
        area = _bounds(component)
        component_mask = component["mask"]
        progress[area][component_mask] = traced[component_mask]
    _inherit_timing(progress, local)
    values = progress[local]
    if not np.isfinite(values).all():
        raise ImageSceneError(f"{rid}: Animator trace omitted source pixels.")
    return np.clip(values, 0, 1)


class _ScenePixels:
    """Common source, ownership and timing-independent stroke computation."""

    def __init__(self, scene: dict, width: int, height: int, fixture_base: str | Path, seed: int):
        self.scene = deepcopy(scene)
        self.width, self.height = width, height
        self.seed = seed
        self.base = Path(fixture_base).resolve()
        self.source_path = _staged(self.base, self.scene["image"])
        source = board(self.source_path)
        if not source.opaque:
            raise ImageSceneError("The complete scene image must be opaque.")
        self.source_sha = source.sha256
        self.original_size = source.size
        self.source, self.content = source.rgb_content((width, height))
        self.regions = self.scene.get("regions", [])
        if not self.regions:
            raise ImageSceneError("A complete scene needs explicit source-image regions.")
        self.count = self.scene.get("frame_count")
        self._mask_files: dict[str, str] = {}
        self._mask_digests: dict[str, str] = {}
        self.masks: dict[str, np.ndarray] = {}
        ids = [region.get("id") for region in self.regions]
        if len(set(ids)) != len(ids) or not all(ids):
            raise ImageSceneError("Region IDs must be nonempty and unique.")
        for region in self.regions:
            if region.get("kind") not in {"text", "graphic"}:
                raise ImageSceneError(f"{region['id']}: region must be text or graphic.")
        # Keep every antialias fringe with its adjacent ink. This prevents
        # faint outlines from appearing before the main graphic's cue.
        self._assign_ownership()
        self._identity = {
            "renderer": RENDERER_VERSION,
            "code": _ENGINE_CODE,
            "source": self.source_sha,
            "size": [width, height],
            "seed": seed,
            "versions": [
                np.__version__,
                cv2.__version__,
                scipy.__version__,
                PIL.__version__,
                skimage.__version__,
            ],
            "background_threshold": BACKGROUND_THRESHOLD,
        }

    def _selector(self, region: dict) -> np.ndarray:
        boxes = list(region.get("boxes", []))
        if "box" in region:
            boxes.append(region["box"])
        polygons = list(region.get("polygons", []))
        if "polygon" in region:
            polygons.append(region["polygon"])
        if boxes or polygons:
            selector = np.zeros((self.height, self.width), dtype=np.uint8)
        for box in boxes:
            # Identical normalized boundaries must map to the same pixel
            # boundary. floor(left)/ceil(right) would give touching regions
            # a spurious one-pixel overlap at fractional pixel coordinates.
            x0 = round(box["x"] * self.width / 1000)
            y0 = round(box["y"] * self.height / 1000)
            x1 = round((box["x"] + box["width"]) * self.width / 1000)
            y1 = round((box["y"] + box["height"]) * self.height / 1000)
            selector[max(y0, 0) : min(y1, self.height), max(x0, 0) : min(x1, self.width)] = 1
        for polygon in polygons:
            points = np.array(
                [
                    [
                        min(round(x * self.width / 1000), self.width - 1),
                        min(round(y * self.height / 1000), self.height - 1),
                    ]
                    for x, y in polygon
                ],
                dtype=np.int32,
            )
            cv2.fillPoly(selector, [points], 1)
        if region.get("mask"):
            path = _staged(self.base, region["mask"])
            opened = mask_image(path)
            self._mask_files[path.relative_to(self.base).as_posix()] = opened.sha256
            self._mask_digests[region["id"]] = opened.sha256
            if opened.size != self.original_size:
                raise ImageSceneError(
                    f"{region['id']}: mask must cover the complete original "
                    f"source canvas {self.original_size}, not a cropped asset."
                )
            external = opened.gray((self.width, self.height)) >= 128
            if boxes or polygons:
                np.logical_and(selector, external, out=external)
            selector = external
        elif not boxes and not polygons:
            raise ImageSceneError(f"{region['id']}: a source mask selector is required.")
        selected = selector.astype(bool, copy=False)
        selected &= self.content
        mode = region.get("pixel_mode", "all")
        if mode == "dark":
            if not hasattr(self, "_neutral_core"):
                rgb = self.source
                peak = np.maximum(np.maximum(rgb[..., 0], rgb[..., 1]), rgb[..., 2])
                neutral = (peak - darkest_channel(rgb)) < 36
                self._neutral_core = neutral & (peak < 160)
                self._neutral_fringe = neutral & (peak < 250)
            cores = selected & self._neutral_core
            # A narrow text selector plus dark-pixel ownership separates a
            # glyph from a colored nucleotide behind it. The colored area
            # remains owned by its graphic region.
            cross = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
            fringe = cv2.dilate(cores.view(np.uint8), cross).view(bool)
            selected &= cores | (fringe & self._neutral_fringe)
        elif mode != "all":
            raise ImageSceneError(f"{region['id']}: unsupported pixel_mode {mode!r}.")
        if "max_glyph_luma" in region:
            if region.get("kind") != "text" or not region.get("mask") or mode != "all":
                raise ImageSceneError(
                    f"{region['id']}: a measured glyph ceiling needs an explicit text mask."
                )
            if not hasattr(self, "_glyph_luma"):
                self._glyph_luma = cv2.cvtColor(self.source, cv2.COLOR_RGB2GRAY)
            selected &= self._glyph_luma <= region["max_glyph_luma"]
        return selected

    def _assign_ownership(self):
        used_text = np.zeros_like(self.content)
        used_graphic = np.zeros_like(self.content)
        for kind in ("text", "graphic"):
            for region in self.regions:
                if region.get("kind") != kind:
                    continue
                rid = region["id"]
                mask = self._selector(region)
                if kind == "graphic":
                    mask &= ~used_text
                    previous = used_graphic
                else:
                    previous = used_text
                overlap = mask & previous
                if overlap.any():
                    raise ImageSceneError(
                        f"{rid}: {int(overlap.sum())} source pixels have overlapping "
                        f"{kind} ownership; use disjoint masks."
                    )
                if not mask.any():
                    raise ImageSceneError(f"{rid}: source region contains no matching ink.")
                self.masks[rid] = mask
                previous |= mask
        self.text_mask = used_text
        uncovered = self.content & ~(used_text | used_graphic)
        if uncovered.any():
            ys, xs = np.where(uncovered)
            raise ImageSceneError(
                f"{int(uncovered.sum())} source-ink pixels have no semantic region; "
                f"pixel extent [{int(xs.min())},{int(ys.min())},"
                f"{int(xs.max()) + 1},{int(ys.max()) + 1}]. "
                "Fix the region selectors instead of revealing leftovers early."
            )

    def _traces(
        self,
        regions: list[dict],
        directory: str | Path | None,
        *,
        max_workers: int = 4,
        cancelled: Callable[[], bool] | None = None,
    ) -> Iterator[tuple[str, tuple[slice, slice], np.ndarray, np.ndarray]]:
        cache = TraceCache(directory) if directory is not None else None

        def trace(region):
            if cancelled and cancelled():
                return None
            rid = region["id"]
            mask = self.masks[rid]
            x, y, w, h = cv2.boundingRect(mask.view(np.uint8))
            area = (slice(y, y + h), slice(x, x + w))
            local = mask[area]
            order_ltr = region.get("component_order") == "left_to_right"
            if cache is not None:
                # Hash actual ownership after text priority, antialias handling
                # and resizing. A neighboring label can change the graphic's mask.
                inputs = dict(
                    self._identity,
                    region=rid,
                    bounds=[x, y, w, h],
                    order_ltr=order_ltr,
                    mask=self._mask_digests.get(rid),
                    ownership=hashlib.sha256(np.ascontiguousarray(local)).hexdigest(),
                )
                key = hashlib.sha256(_canonical(inputs).encode()).digest()
                saved = cache.read(key, cv2.countNonZero(local.view(np.uint8)))
                if saved is not None:
                    return rid, area, local, saved
            progress = _trace_progress(rid, local, self.source[area], order_ltr, cancelled)
            if progress is None:
                return None
            if cache is not None:
                cache.write(key, progress)
            return rid, area, local, progress

        workers = min(len(regions), max_workers, max(2, min(4, os.cpu_count() or 4)))
        try:
            if workers > 1:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    yield from filter(None, pool.map(trace, regions))
            else:
                yield from filter(None, map(trace, regions))
        finally:
            if cache is not None:
                cache.trim()


def precompute_traces(
    scene: dict,
    fixture_base: str | Path,
    trace_cache_dir: str | Path,
    *,
    width: int = 1920,
    height: int = 1080,
    seed: int = 7,
    max_workers: int = 4,
    cancelled: Callable[[], bool] | None = None,
) -> int:
    """Warm approved graphics from staged image and regions, without a timeline."""
    if cancelled and cancelled():
        return 0
    source = _ScenePixels(scene, width, height, fixture_base, seed)
    graphics = [region for region in source.regions if region["kind"] == "graphic"]
    return sum(
        1
        for _ in source._traces(
            graphics, trace_cache_dir, max_workers=max_workers, cancelled=cancelled
        )
    )


class ImageSceneRenderer(_ScenePixels):
    """Random-access reveal of the original full-canvas source pixels.

    Text regions take precedence over graphics. Graphic/graphic and text/text
    overlaps on actual ink are errors, as is any unowned ink. Geometry selects
    masks in 0..1000 source-canvas coordinates; it never places or transforms
    source objects. Two-pixel antialias fringes around ink follow their ink.
    Remaining near-white source pixels appear only after all regions complete:
    source shadows must not leave faint outlines of future diagrams on screen.
    """

    def __init__(
        self,
        scene: dict,
        events: list[dict],
        width: int,
        height: int,
        fps: int,
        fixture_base: str | Path,
        seed: int = 7,
        cache_dir: str | Path | None = None,
        *,
        trace_cache_dir: str | Path | None = None,
    ):
        # Snapshot source and cues independently of subsequent caller edits.
        super().__init__(scene, width, height, fixture_base, seed)
        self.events = deepcopy(events)
        self.fps = fps
        self._events_by_id = self._validate_events()
        self.completion_frame = max(event["end_frame"] for event in self.events)
        self.timing = np.full((height, width), self.completion_frame, dtype=np.int32)
        digest = dict(
            self._identity,
            fps=fps,
            regions=self.regions,
            events=self.events,
            masks=self._mask_files,
        )
        self.cache_key = hashlib.sha256(_canonical(digest).encode()).hexdigest()
        cache_path = None
        if cache_dir is not None:
            cache_path = Path(cache_dir) / f"image-scene-{self.cache_key}.npz"
            if cache_path.is_file():
                try:
                    with (
                        cache_path.open("rb") as archive,
                        np.load(archive, allow_pickle=False) as cached,
                    ):
                        candidate = cached["timing"]
                        if (
                            candidate.dtype != np.int32
                            or not candidate.flags.c_contiguous
                            or cached["digest"].item() != _timing_digest(self.cache_key, candidate)
                        ):
                            candidate = None
                except (BadZipFile, EOFError, OSError, ValueError, TypeError, KeyError):
                    # Older jobs could leave a partially written cache after interruption.
                    candidate = None
                if candidate is not None and candidate.shape == self.timing.shape:
                    self.timing = candidate
                    self._check_timing()
                    return
        self._trace_regions(trace_cache_dir)
        self._check_timing()
        if cache_path is not None:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            # Identical boards can reach the same content-addressed cache concurrently.
            # A reader must only ever open a complete ZIP archive.
            with TemporaryDirectory(dir=cache_path.parent) as stage:
                temporary = Path(stage) / "timing.npz"
                np.savez(
                    temporary,
                    timing=self.timing,
                    digest=_timing_digest(self.cache_key, self.timing),
                )
                try:
                    temporary.replace(cache_path)
                except PermissionError:
                    if not cache_path.is_file():
                        raise
                    # Windows can hold the other writer's completed cache open for reading.

    def _validate_events(self) -> dict[str, dict]:
        events = {}
        region_by_id = {region["id"]: region for region in self.regions}
        for event in self.events:
            rid = event.get("region_id")
            if rid not in region_by_id:
                raise ImageSceneError(f"Unknown source-image region {rid!r}.")
            if rid in events:
                raise ImageSceneError(f"{rid}: exactly one reveal cue is required.")
            region = region_by_id[rid]
            kind = region.get("kind")
            expected = "show" if kind == "text" else "reveal"
            if event.get("action") != expected:
                raise ImageSceneError(
                    f"{rid}: {kind} regions require {expected}; text appears instantly "
                    "and source graphics cannot move, hide, or change."
                )
            start, end = event.get("start_frame"), event.get("end_frame")
            if not all(isinstance(v, int) and not isinstance(v, bool) for v in (start, end)):
                raise ImageSceneError(f"{rid}: compiled cue frames must be integers.")
            if start < 0 or end < start:
                raise ImageSceneError(f"{rid}: invalid cue frame window.")
            if kind == "text" and end != start:
                raise ImageSceneError(f"{rid}: text must appear in one frame.")
            if kind == "graphic" and end <= start:
                raise ImageSceneError(f"{rid}: a graphic reveal needs positive duration.")
            if self.count is not None and end >= self.count:
                raise ImageSceneError(f"{rid}: reveal must finish before the scene ends.")
            events[rid] = event
        missing = set(region_by_id) - set(events)
        if missing:
            raise ImageSceneError(f"Source regions have no cue: {sorted(missing)}")
        return events

    def _trace_regions(self, trace_cache_dir):
        # Text ownership is already established. Only graphics need stroke timing.
        graphic_tasks = []
        for region in self.regions:
            rid = region["id"]
            mask = self.masks[rid]
            event = self._events_by_id[rid]
            start, end = event["start_frame"], event["end_frame"]
            if region["kind"] == "text":
                self.timing[mask] = start
                continue
            if end - start == 1:
                self.timing[mask] = end
                continue
            graphic_tasks.append(region)

        for rid, area, local, progress in self._traces(graphic_tasks, trace_cache_dir):
            event = self._events_by_id[rid]
            start, end = event["start_frame"], event["end_frame"]
            # Keep the original float32 multiplication, ceiling and clamping.
            frames = start + np.ceil(progress * (end - start)).astype(np.int32)
            self.timing[area][local] = np.clip(frames, start, end)

    def _check_timing(self):
        for rid, mask in self.masks.items():
            event = self._events_by_id[rid]
            values = self.timing[mask]
            if values.min() < event["start_frame"] or values.max() > event["end_frame"]:
                raise ImageSceneError(f"{rid}: pixel timings escape the narration cue.")
        if np.any(self.timing[self.content] < 0):
            raise ImageSceneError("The timing map omits source image content.")
        if np.any(self.timing[~self.content] != self.completion_frame):
            raise ImageSceneError("Unowned near-white background may not reveal future art.")
        for array in (self.source, self.timing, self.content, *self.masks.values()):
            array.setflags(write=False)

    def render_rgb(self, frame: int) -> np.ndarray:
        """Every visible pixel is the unchanged source pixel at that position."""
        # Hidden RGB channels become 0xff, visible channels OR with zero.
        # Avoid NumPy's per-pixel scatter over a mostly hidden 1080p frame.
        hidden = (self.timing > frame).view(np.uint8)
        np.negative(hidden, out=hidden)
        output = cv2.cvtColor(hidden, cv2.COLOR_GRAY2RGB)
        np.bitwise_or(output, self.source, out=output)
        return output

    def render_frame(self, frame: int) -> Image.Image:
        return Image.fromarray(self.render_rgb(frame))

    def manifest(self) -> dict:
        completed = max(event["end_frame"] for event in self.events)
        final = self.render_rgb(completed)
        return {
            "renderer": "whole_scene_image",
            "renderer_version": self._identity["renderer"],
            "image": self.source_path.relative_to(self.base).as_posix(),
            "image_sha256": self.source_sha,
            "source_size": list(self.original_size),
            "size": [self.width, self.height],
            "fps": self.fps,
            "seed": self.seed,
            "pixel_timing_sha256": hashlib.sha256(self.timing).hexdigest(),
            "source_frame_sha256": hashlib.sha256(self.source).hexdigest(),
            "cache_key": self.cache_key,
            "background_threshold": BACKGROUND_THRESHOLD,
            "background_visibility": "restore original near-white pixels only after all regions complete",
            "near_white_background_pixels": int((~self.content).sum()),
            "source_ink_pixels": int(self.content.sum()),
            "text_animation": "instant_original_source_pixels",
            "graphics_animation": "animator_source_pixel_trace",
            "source_positions_unchanged": True,
            "native_text_or_shape_generation": False,
            "final_frame_equals_resized_source": bool(np.array_equal(final, self.source)),
            "identity_check_stage": "RGB frame before lossy H.264 encoding",
            "regions": [
                {
                    "id": region["id"],
                    "kind": region["kind"],
                    "pixels": int(self.masks[region["id"]].sum()),
                    "mask_sha256": hashlib.sha256(self.masks[region["id"]]).hexdigest(),
                    "start_frame": self._events_by_id[region["id"]]["start_frame"],
                    "end_frame": self._events_by_id[region["id"]]["end_frame"],
                }
                for region in self.regions
            ],
        }

    def frames(self) -> Iterator[np.ndarray | None]:
        """Yield a borrowed RGB buffer per change and None for unchanged frames.

        Consume each array before requesting the next frame. Copy it to retain
        a snapshot, or call render_rgb for an independent random-access frame.
        """
        # Holding a bound generator would also retain all per-region masks
        # during encoding and while a second board is being traced.
        return _frames(self.source, self.timing, self.completion_frame, self.count)


def _frames(
    source: np.ndarray, timing: np.ndarray, completion_frame: int, count: int
) -> Iterator[np.ndarray | None]:
    if type(count) is not int or count <= 0:
        raise ImageSceneError("Scene frame_count must be a positive integer.")
    buffer = np.full_like(source, 255)
    # Treat each RGB triplet as one opaque pixel for indexed copies.
    flat_source = source.view("V3").ravel()
    flat_buffer = buffer.view("V3").ravel()

    # Only sort the ink that appears before completion. The remaining
    # paper and antialiasing can cover nearly the entire canvas.
    selected = np.flatnonzero(timing < completion_frame)
    dtype = np.uint16 if completion_frame <= 65535 else np.int32
    times = timing.ravel()[selected].astype(dtype, copy=False)
    order = np.argsort(times, kind="stable")
    selected = selected[order]
    ends = np.searchsorted(times[order], np.arange(completion_frame, dtype=dtype), side="right")
    del times, order, timing

    committed = 0
    for frame, newly_visible in enumerate(ends):
        changed = newly_visible > committed
        if changed:
            indices = selected[committed:newly_visible]
            flat_buffer[indices] = flat_source[indices]
            committed = newly_visible
        yield buffer if changed or frame == 0 else None

    # A tiny stroke can finish before the cue ends. Preserve the hold
    # signal if there are no background or final ink pixels left to add.
    if completion_frame == 0 or not np.array_equal(buffer, source):
        np.copyto(buffer, source)
        yield buffer
    else:
        yield None
    yield from repeat(None, count - completion_frame - 1)
