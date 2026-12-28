"""Pixel, cue, and cache invariants for the whiteboard renderer."""

import gc
import weakref
from copy import deepcopy
from hashlib import sha256

import numpy as np
import pytest
from PIL import Image
from scipy import ndimage

from chalk.animation import (
    ImageSceneError,
    ImageSceneRenderer,
    analysis_scope,
    image_scene,
    precompute_traces,
    source_content,
)
from chalk.animation.engine import Animator


@pytest.fixture
def canvas(tmp_path):
    # A small original board with two glyphs, a bordered pastel fill and a
    # branching line. Include antialiasing and one isolated near-white mark.
    rgb = np.full((96, 160, 3), 255, np.uint8)
    rgb[6:17, 57:61] = rgb[6:17, 65:69] = 12
    rgb[6:8, 57:69] = 12
    rgb[8:17, 61] = 252
    rgb[32:84, 14:71] = (14, 14, 14)
    rgb[35:81, 17:68] = (156, 219, 246)
    rgb[31:81, 110:113] = (34, 77, 112)
    rgb[31:34, 90:138] = rgb[60:63, 90:138] = (34, 77, 112)
    rgb[89, 90] = 252
    Image.fromarray(rgb).save(tmp_path / "board.png")
    label = np.zeros(rgb.shape[:2], np.uint8)
    label[:22] = 255
    Image.fromarray(label).save(tmp_path / "label.png")
    scene = {
        "image": "board.png",
        "frame_count": 54,
        "regions": [
            {
                "id": "box",
                "kind": "graphic",
                "box": {"x": 0, "y": 0, "width": 500, "height": 1000},
            },
            {
                "id": "branch",
                "kind": "graphic",
                "box": {"x": 500, "y": 0, "width": 500, "height": 1000},
            },
            {"id": "label", "kind": "text", "mask": "label.png"},
        ],
    }
    events = [
        {"region_id": "box", "action": "reveal", "start_frame": 2, "end_frame": 31},
        {"region_id": "branch", "action": "reveal", "start_frame": 32, "end_frame": 48},
        {"region_id": "label", "action": "show", "start_frame": 20, "end_frame": 20},
    ]
    return scene, events, 160, 96, 25, tmp_path


def test_instant_text_and_exact_source_ownership(canvas):
    renderer = ImageSceneRenderer(*canvas)
    source = renderer.source
    label = renderer.masks["label"]
    assert label[12, 61]  # Near-white fringe belongs to the label.
    assert not np.any(label & renderer.masks["box"])
    assert np.all(renderer.render_rgb(19)[label] == 255)
    assert np.array_equal(renderer.render_rgb(20)[label], source[label])
    assert np.all(renderer.render_rgb(31)[renderer.masks["branch"]] == 255)
    assert np.all(renderer.render_rgb(47)[89, 90] == 255)
    assert np.array_equal(renderer.render_rgb(48), source)
    assert renderer.manifest()["final_frame_equals_resized_source"]
    assert not any(a.flags.writeable for a in [source, renderer.timing, *renderer.masks.values()])


def test_streaming_iterator_does_not_pin_scene_analysis(canvas):
    renderer = ImageSceneRenderer(*canvas)
    expected = [renderer.render_rgb(i) for i in range(renderer.count)]
    reference = weakref.ref(renderer)
    mask = weakref.ref(renderer.masks["box"])
    timing = weakref.ref(renderer.timing)
    frames = renderer.frames()
    del renderer
    gc.collect()
    assert reference() is None and mask() is None
    shown = None
    for frame, wanted in zip(frames, expected, strict=True):
        if frame is not None:
            shown = frame
        assert timing() is None
        assert np.array_equal(shown, wanted)


def test_marker_precedes_fill_and_graphic_reveal_is_incremental(canvas):
    renderer = ImageSceneRenderer(*canvas)
    outline = renderer.masks["box"] & (renderer.source[..., 0] == 14)
    fill = renderer.masks["box"] & (renderer.source[..., 0] == 156)
    assert renderer.timing[outline].max() <= renderer.timing[fill].min()
    assert np.unique(renderer.timing[outline]).size > 4
    assert np.unique(renderer.timing[fill]).size > 4
    assert np.unique(renderer.timing[renderer.masks["branch"]]).size > 4


def test_fast_component_depth_matches_padded_euclidean_reference():
    mask = np.zeros((200, 480), bool)
    mask[:24, :100] = True
    y, x = np.ogrid[:200, :480]
    mask |= (x - 109) ** 2 + (y - 118) ** 2 <= 55**2
    mask[38:, 400:425] = True
    parts = Animator().build_connected_components(mask)
    assert len(parts) == 3
    for part in parts:
        reference = ndimage.distance_transform_edt(np.pad(part["mask"], 1))
        assert part["max_depth"] == float(reference.max())
    # A 24-pixel line touches the fill threshold exactly.
    assert parts[0]["max_depth"] == 12 and not parts[0]["is_fill"]


def test_scheduled_components_store_only_their_bounds_and_match_full_canvas():
    mask = np.zeros((310, 560), bool)
    mask[:22, :180] = True
    mask[48:260, 59:348] = True
    mask[110:130, 110:150] = False
    mask[35:, 424:430] = mask[131:138, 375:539] = True
    animator = Animator(brush_fill_min_probability=1, brush_fill_max_probability=1)
    full = animator.build_connected_components(mask)
    crops = image_scene._scheduled_components(animator, mask, 16)
    assert len(full) == len(crops) == 3
    for part, crop in zip(full, crops, strict=True):
        area = image_scene._bounds(part)
        assert image_scene._bounds(crop) == area
        assert np.array_equal(crop["mask"], part["mask"][area])
        assert np.array_equal(crop["solid_mask"], part["solid_mask"][area])
        expected = animator.trace_component(part, 0.11, 0.78)[area]
        measured = image_scene._trace_crop(animator, crop, 0.11, 0.78)
        np.testing.assert_array_equal(measured, expected)


def test_original_branch_loop_brush_and_antialias_timings():
    rgb = np.full((274, 486, 3), 255, np.uint8)
    rgb[20:249, 19:238] = 18
    rgb[26:243, 25:232] = (174, 220, 248)
    rgb[84:89, 25:127] = 18
    rgb[130:211, 77:82] = rgb[162:168, 49:105] = 18
    rgb[72:213, 338:343] = (13, 48, 156)
    rgb[147:152, 275:394] = rgb[72:77, 300:385] = (13, 48, 156)
    rgb[150:206, 420:475] = 17
    rgb[153:203, 423:472] = 255
    rgb[255:258, 445:448] = 242
    rgb[16:18, 20:22] = 252
    values = image_scene._trace_progress("ink", source_content(rgb), rgb, False, None)
    # All ink reveal frames from f751b00, including the 43,698-pixel brush fill.
    frames = np.ceil(values * 127).astype(np.uint8)
    assert sha256(frames).hexdigest() == (
        "83378cfab699191eac196a04de40c5ac45678cac4739860d6f9f037b86796682"
    )


def test_skeleton_links_include_diagonals_and_stop_at_canvas_edges():
    skeleton = np.zeros((19, 23), bool)
    skeleton[0, :12] = skeleton[:13, 11] = True
    np.fill_diagonal(skeleton, True)
    skeleton[-1, -1] = True  # Disconnected, even from the opposite corner.
    kernel = np.ones((3, 3), np.int16)
    kernel[1, 1] = 0
    degree = ndimage.convolve(skeleton.astype(np.int16), kernel, mode="constant")
    np.testing.assert_array_equal(Animator._skeleton_degree(skeleton), degree)
    frontier = np.zeros_like(skeleton)
    frontier[0, 0] = True
    expected = np.full(skeleton.shape, np.inf, np.float32)
    distance = 0
    while frontier.any():
        expected[frontier] = distance
        frontier = ndimage.binary_dilation(frontier, kernel) & skeleton & ~np.isfinite(expected)
        distance += 1
    np.testing.assert_array_equal(Animator._bfs_skeleton(skeleton, (0, 0)), expected)


def test_small_fill_and_stroke_timing_ignore_outer_margins():
    rgb = np.full((80, 120, 3), 255, np.uint8)
    rgb[5:76, 8:111] = (15, 12, 10)
    rgb[10:70, 14:57] = (165, 210, 245)
    rgb[10:70, 62:105] = (212, 244, 178)
    padded = np.pad(rgb, ((85, 115), (135, 155), (0, 0)), constant_values=255)
    original = image_scene._trace_progress("shape", source_content(rgb), rgb, False, None)
    shifted = image_scene._trace_progress("shape", source_content(padded), padded, False, None)
    np.testing.assert_array_equal(original, shifted)


def test_borrowed_sequential_frames_match_random_access_and_hold_tail(canvas):
    renderer = ImageSceneRenderer(*canvas)
    last = None
    held = []
    for index, frame in enumerate(renderer.frames()):
        if frame is None:
            held.append(index)
        else:
            if last is not None:
                assert frame is last
            last = frame
        assert last is not None
        assert last.dtype == np.uint8 and last.flags.c_contiguous
        assert np.array_equal(last, renderer.render_rgb(index))
        on_paper = (last == 255).all(axis=2)
        assert np.array_equal(last[~on_paper], renderer.source[~on_paper])
    assert index + 1 == canvas[0]["frame_count"]
    assert held[-5:] == [49, 50, 51, 52, 53]


@pytest.mark.parametrize(
    ("start", "end", "paper", "changes"),
    [(0, 0, False, [0]), (2, 8, True, [0, 2, 8]), (65536, 65540, False, [0, 65536])],
)
def test_first_frame_and_completion_hold_for_single_pixel(tmp_path, start, end, paper, changes):
    rgb = np.full((5, 12, 3), 255, np.uint8)
    rgb[1, 0] = (16, 61, 144)
    if paper:
        rgb[4, 11] = 252
    Image.fromarray(rgb).save(tmp_path / "ink.png")
    region = dict(
        id="dot",
        kind="graphic" if end else "text",
        box=dict(x=0, y=0, width=1000, height=1000),
    )
    scene = dict(image="ink.png", regions=[region], frame_count=end + 3)
    event = dict(
        region_id="dot", action="reveal" if end else "show", start_frame=start, end_frame=end
    )
    renderer = ImageSceneRenderer(scene, [event], 12, 5, 25, tmp_path)
    emitted = []
    for index, frame in enumerate(renderer.frames()):
        if frame is not None:
            emitted.append(index)
            np.testing.assert_array_equal(frame, renderer.render_rgb(index))
    assert emitted == changes and index + 1 == scene["frame_count"]


def test_warm_traces_can_be_retimed_without_retracing(canvas, monkeypatch):
    scene, events, w, h, _, root = canvas
    traces = root / "cache"
    expected = ImageSceneRenderer(*canvas)
    with analysis_scope():
        assert precompute_traces(scene, root, traces, width=w, height=h) == 2
        assert len(list(traces.glob("*.trace"))) == 2
        monkeypatch.setattr(image_scene, "_trace_progress", lambda *_: pytest.fail("cache miss"))
        hit = ImageSceneRenderer(*canvas, trace_cache_dir=traces)
        assert np.array_equal(expected.timing, hit.timing)
        events[0]["end_frame"] = 21
        retimed = ImageSceneRenderer(*canvas, trace_cache_dir=traces)
        assert retimed.timing[retimed.masks["box"]].max() <= 21
        assert not np.array_equal(expected.timing, retimed.timing)
        assert expected.events[0]["end_frame"] == 31


def test_corrupt_trace_and_frame_cache_recover_exact_timing(canvas):
    cache = canvas[-1] / "cache"
    traces = cache / "progress"
    before = ImageSceneRenderer(*canvas, cache_dir=cache, trace_cache_dir=traces)
    timing = next(cache.glob("*.npz"))
    timing.write_bytes(b"incomplete")
    for path in traces.glob("*.trace"):
        data = path.read_bytes()
        path.write_bytes(bytes([data[0] ^ 1]) + data[1:])
    after = ImageSceneRenderer(*canvas, cache_dir=cache, trace_cache_dir=traces)
    assert before.manifest() == after.manifest()
    assert timing.stat().st_size > 10


def test_detached_faint_paper_inherits_stroke_time():
    board = np.full((144, 192, 3), 255, np.uint8)
    board[70:74, 12:177] = 32
    faint = board.copy()
    for y in range(0, 144, 8):
        if 64 <= y <= 80:
            continue
        for x in range(0, 192, 8):
            faint[y : y + 4, x : x + 4] = 242
    clean, noisy = source_content(board), source_content(faint)
    baseline = image_scene._trace_progress("stroke", clean, board, False, None)
    traced = image_scene._trace_progress("stroke", noisy, faint, False, None)
    assert np.isfinite(traced).all() and traced.size == noisy.sum()
    assert np.array_equal(traced[clean[noisy]], baseline)


def test_cancelled_warmup_does_not_write_traces(canvas):
    root = canvas[-1]
    traces = root / "cache"
    assert precompute_traces(canvas[0], root, traces, cancelled=lambda: True) == 0
    assert not traces.exists()


@pytest.mark.parametrize("problem", ["slow_text", "overlap", "incomplete", "late", "unconfined"])
def test_reject_invalid_input_before_drawing(canvas, problem):
    scene, events, *rest = deepcopy(canvas)
    if problem == "slow_text":
        events[-1]["end_frame"] += 1
    elif problem == "overlap":
        scene["regions"][1]["box"] = scene["regions"][0]["box"]
    elif problem == "incomplete":
        del scene["regions"][1]
    elif problem == "late":
        events[1]["end_frame"] = scene["frame_count"]
    elif problem == "unconfined":
        scene["image"] = "../board.png"
    with pytest.raises(ImageSceneError):
        ImageSceneRenderer(scene, events, *rest)
