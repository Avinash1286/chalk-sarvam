"""Validation and frame compilation for narration-directed, complete-image videos.

Coordinates are always named x/y/width/height in a 0..1000 canvas. Speech
anchors identify occurrences of words in the *known script*, never ASR text.
"""

from __future__ import annotations

import heapq
import math
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from PIL import Image

from ..storyboard.core import (
    SAMPLE_RATE,
    SCRIPT_WORD,
    PlanError,
    anchor_token_span,
    phrase_matches,
    script_tokens,
)

PLAN_KEYS = {
    "schema_version",
    "title",
    "size",
    "fps",
    "seed",
    "voice",
    "background",
    "scenes",
    "description",
    "sources",
    "provenance",
}
SCENE_KEYS = {
    "id",
    "title",
    "learning_goal",
    "narration",
    "image",
    "regions",
    "cues",
    "lead_in",
    "tail_hold",
    "layout",
    "accuracy_notes",
    "background",
    "notes",
}
NARRATION_KEYS = {"id", "text", "tts_text", "pause_after", "speed"}
REGION_KEYS = {
    "id",
    "kind",
    "box",
    "boxes",
    "polygon",
    "polygons",
    "mask",
    "pixel_mode",
    "description",
    "component_order",
    "max_glyph_luma",
}
CUE_KEYS = {
    "id",
    "region_id",
    "action",
    "anchor",
    "offset_seconds",
    "duration",
    "depends_on",
    "notes",
}
ACTIONS = {"reveal", "show"}
ID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
MIN_ANCHOR_CONFIDENCE = 0.15


class WeakAlignment(PlanError):
    """The measured onset cannot safely drive the planned cue."""


def _error(condition: bool, message: str) -> None:
    if not condition:
        raise PlanError(message)


def _keys(value: dict, allowed: set[str], where: str) -> None:
    _error(isinstance(value, dict), f"{where} must be an object")
    extras = set(value) - allowed
    _error(not extras, f"{where}: unknown fields {sorted(extras)}")


def _number(value: Any, where: str, low: float | None = None, high: float | None = None) -> float:
    _error(
        isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value),
        f"{where} must be a finite number",
    )
    _error(low is None or value >= low, f"{where} must be >= {low}")
    _error(high is None or value <= high, f"{where} must be <= {high}")
    return value


def _identifier(value: Any, where: str) -> None:
    _error(
        isinstance(value, str) and bool(ID.fullmatch(value)),
        f"{where} must be a stable identifier (letters, numbers, _ or -)",
    )


def _box(box: dict, where: str) -> None:
    _keys(box, {"x", "y", "width", "height"}, where)
    _error(set(box) == {"x", "y", "width", "height"}, f"{where}: incomplete box")
    for axis in ("x", "y", "width", "height"):
        _number(box[axis], f"{where}.{axis}", 0, 1000)
    _error(box["width"] > 0 and box["height"] > 0, f"{where}: empty box")
    _error(
        box["x"] + box["width"] <= 1000.001 and box["y"] + box["height"] <= 1000.001,
        f"{where}: outside canvas",
    )


def _points(points: Any, where: str) -> None:
    _error(
        isinstance(points, list) and len(points) >= 2, f"{where} needs at least two [x, y] points"
    )
    for point in points:
        _error(
            isinstance(point, (list, tuple)) and len(point) == 2, f"{where} points must be [x, y]"
        )
        for coordinate in point:
            _number(coordinate, where, 0, 1000)


def validate_plan(plan: dict, base_dir: Path | None = None, *, check_files: bool = True) -> dict:
    """Return a validated independent copy with explicit defaults.

    ``base_dir`` resolves whole-image and ownership-mask paths. Network URLs are never supported.
    API callers must additionally restrict paths to their owned asset directory.
    """
    plan = deepcopy(plan)
    _keys(plan, PLAN_KEYS, "plan")
    _error(
        plan.get("schema_version") == 2,
        "schema_version must be 2: one complete image per scene; native layered v1 plans are unsupported",
    )
    _error(
        isinstance(plan.get("title"), str) and bool(plan["title"].strip()), "plan.title is required"
    )
    size = plan.setdefault("size", [1920, 1080])
    _error(
        isinstance(size, list)
        and len(size) == 2
        and all(
            isinstance(n, int) and not isinstance(n, bool) and 64 <= n <= 4096 and n % 2 == 0
            for n in size
        ),
        "size must be two even integers between 64 and 4096",
    )
    fps = plan.get("fps")
    _error(fps == 25 and size == [1920, 1080], "Expected 1080p at 25 fps")
    _error(
        isinstance(fps, int) and not isinstance(fps, bool) and 1 <= fps <= 60,
        "fps must be an integer between 1 and 60",
    )
    _error(24000 % fps == 0, "fps must divide 24000 for sample-exact frame boundaries")
    seed = plan.get("seed")
    _error(isinstance(seed, int) and seed == 7, "seed must be an unsigned 32-bit integer")
    _error("voice" in plan, "voice is required")
    _error(isinstance(plan["voice"], str) and bool(plan["voice"]), "voice is required")
    _error("background" in plan, "background is required")
    _error(
        isinstance(plan["background"], str) and plan["background"].upper() == "#FFFFFF",
        "plan.background must be #FFFFFF",
    )

    def file_ref(value: Any, where: str) -> str:
        _error(isinstance(value, str) and value.strip(), f"{where}: invalid path")
        _error("://" not in value, f"{where}: only local paths are supported")
        path = Path(value)
        _error(not check_files or base_dir is not None, "Staged plan requires base directory")
        if base_dir is not None:
            path = (base_dir / path).resolve()
            _error(path.is_relative_to(base_dir.resolve()), f"{where}: outside work directory")
        if check_files:
            _error(path.is_file(), f"{where}: file not found")
        return str(path) if base_dir is not None else value

    scenes = plan.get("scenes")
    _error(isinstance(scenes, list) and bool(scenes), "plan needs scenes")
    scene_ids: set[str] = set()
    for scene in scenes:
        _keys(scene, SCENE_KEYS, "scene")
        sid = scene.get("id")
        _identifier(sid, "scene.id")
        _error(sid not in scene_ids, f"duplicate scene id: {sid}")
        scene_ids.add(sid)
        _error(bool(scene.get("title")), f"{sid}: title is required")
        _error(bool(scene.get("learning_goal")), f"{sid}: learning_goal is required")
        _number(scene.setdefault("lead_in", 0.35), f"{sid}.lead_in", 0, 10)
        _number(scene.setdefault("tail_hold", 0.8), f"{sid}.tail_hold", 0, 30)
        if "background" in scene:
            _error(
                isinstance(scene["background"], str) and scene["background"].upper() == "#FFFFFF",
                f"{sid}.background must be #FFFFFF",
            )
        utterances = scene.get("narration")
        _error(isinstance(utterances, list) and bool(utterances), f"{sid}: narration is required")
        utterance_by_id = {}
        for utterance in utterances:
            _keys(utterance, NARRATION_KEYS, f"{sid}.narration")
            uid = utterance.get("id")
            _identifier(uid, f"{sid}.utterance.id")
            _error(uid not in utterance_by_id, f"{sid}: duplicate utterance {uid}")
            text = utterance.get("text")
            _error(isinstance(text, str) and bool(script_tokens(text)), f"{uid}: empty text")
            _error(
                script_tokens(utterance.get("tts_text", text)) == script_tokens(text),
                f"{uid}: tts_text may change punctuation, never script words",
            )
            _number(utterance.setdefault("pause_after", 0.2), f"{uid}.pause_after", 0, 10)
            _number(utterance.setdefault("speed", 1.0), f"{uid}.speed", 0.5, 2)
            utterance_by_id[uid] = utterance
        scene["image"] = file_ref(scene.get("image"), f"{sid}.image")
        regions = scene.get("regions")
        _error(isinstance(regions, list) and bool(regions), f"{sid}: regions are required")
        region_by_id = {}
        for region in regions:
            _keys(region, REGION_KEYS, f"{sid}.region")
            rid = region.get("id")
            _identifier(rid, f"{sid}.region.id")
            _error(rid not in region_by_id, f"{sid}: duplicate region {rid}")
            kind = region.get("kind")
            _error(kind in {"graphic", "text"}, f"{rid}: kind must be graphic or text")
            if "component_order" in region:
                _error(
                    kind == "graphic" and region["component_order"] == "left_to_right",
                    f"{rid}: left_to_right component order is available only for graphics",
                )
            selectors = {"box", "boxes", "polygon", "polygons", "mask"} & set(region)
            _error(bool(selectors), f"{rid}: a source-pixel ownership selector is required")
            if "box" in region:
                _box(region["box"], f"{rid}.box")
            if "boxes" in region:
                _error(
                    isinstance(region["boxes"], list) and bool(region["boxes"]),
                    f"{rid}.boxes must be a nonempty list",
                )
                for index, box in enumerate(region["boxes"]):
                    _box(box, f"{rid}.boxes[{index}]")
            polygons = [region["polygon"]] if "polygon" in region else []
            if "polygons" in region:
                _error(
                    isinstance(region["polygons"], list) and bool(region["polygons"]),
                    f"{rid}.polygons must be a nonempty list",
                )
                polygons += region["polygons"]
            for polygon in polygons:
                _points(polygon, f"{rid}.polygon")
                _error(len(polygon) >= 3, f"{rid}.polygon needs at least three points")
            if "mask" in region:
                region["mask"] = file_ref(region["mask"], f"{rid}.mask")
                _error(
                    Path(region["mask"]).suffix.lower() == ".png",
                    f"{rid}.mask must be a PNG ownership mask",
                )
            mode = region.setdefault("pixel_mode", "all")
            _error(mode in {"all", "dark"}, f"{rid}: pixel_mode must be all or dark")
            _error(kind == "text" or mode == "all", f"{rid}: dark selectors are only for text")
            if "max_glyph_luma" in region:
                _error(
                    kind == "text" and mode == "all" and "mask" in region,
                    f"{rid}: max_glyph_luma requires a full-color explicit text mask",
                )
                _number(region["max_glyph_luma"], f"{rid}.max_glyph_luma", 0, 255)
            region_by_id[rid] = region
        cues = scene.get("cues")
        _error(isinstance(cues, list) and bool(cues), f"{sid}: cues are required")
        cue_by_id = {}
        controlled = set()
        for cue in cues:
            _keys(cue, CUE_KEYS, f"{sid}.cue")
            cid = cue.get("id")
            _identifier(cid, f"{sid}.cue.id")
            _error(cid not in cue_by_id, f"{sid}: duplicate cue {cid}")
            rid = cue.get("region_id")
            _error(rid in region_by_id, f"{cid}: unknown region {rid}")
            _error(
                rid not in controlled,
                f"{cid}: each region has exactly one monotonic appearance cue",
            )
            action = cue.get("action")
            _error(
                action in ACTIONS,
                f"{cid}: unsupported action {action}; only reveal/show are supported",
            )
            if region_by_id[rid]["kind"] == "text":
                _error(
                    action == "show", f"{cid}: source-image text must appear instantly with show"
                )
            else:
                _error(action == "reveal", f"{cid}: graphics must use source-image reveal")
            duration = _number(
                cue.setdefault("duration", 0 if action == "show" else 0.8), f"{cid}.duration", 0, 30
            )
            _error(action != "show" or duration == 0, f"{cid}: show must have zero duration")
            _error(action != "reveal" or duration > 0, f"{cid}: reveal needs a positive duration")
            _number(cue.setdefault("offset_seconds", 0), f"{cid}.offset_seconds", -30, 30)
            anchor = cue.get("anchor")
            _error(isinstance(anchor, dict), f"{cid}: anchor is required")
            if "scene" in anchor:
                _error(
                    set(anchor) == {"scene"} and anchor["scene"] in {"start", "end"},
                    f"{cid}: boundary anchor must be {{'scene':'start'|'end'}}",
                )
            else:
                _keys(anchor, {"utterance_id", "phrase", "occurrence", "edge"}, f"{cid}.anchor")
                uid = anchor.get("utterance_id")
                _error(uid in utterance_by_id, f"{cid}: unknown utterance {uid}")
                _error(
                    anchor.get("edge", "start") in {"start", "end"}, f"{cid}: invalid anchor edge"
                )
                anchor_token_span(utterance_by_id[uid]["text"], anchor, cid)
            dependencies = cue.setdefault("depends_on", [])
            _error(
                isinstance(dependencies, list) and all(isinstance(d, str) for d in dependencies),
                f"{cid}: depends_on must contain cue IDs",
            )
            cue_by_id[cid] = cue
            controlled.add(rid)
        _error(set(region_by_id) == controlled, f"{sid}: every region needs exactly one cue")
        visiting, visited = set(), set()

        def visit(
            cid: str, *, sid=sid, visiting=visiting, visited=visited, cue_by_id=cue_by_id
        ) -> None:
            _error(cid not in visiting, f"{sid}: cyclic dependency at {cid}")
            if cid in visited:
                return
            visiting.add(cid)
            for dependency in cue_by_id[cid]["depends_on"]:
                _error(dependency in cue_by_id, f"{cid}: unknown dependency {dependency}")
                visit(dependency)
            visiting.remove(cid)
            visited.add(cid)

        for cid in cue_by_id:
            visit(cid)
    return plan


def _aligned_phrase(utterance: dict, anchor: dict, where: str) -> dict:
    first, last = anchor_token_span(utterance["text"], anchor, where)
    lexical = []
    for word in utterance["words"]:
        lexical.extend([word] * len(script_tokens(word["word"])))
    _error(
        [token for word in utterance["words"] for token in script_tokens(word["word"])]
        == script_tokens(utterance["text"]),
        f"{where}: aligned words do not exactly represent the known script",
    )
    chosen = lexical[first:last]
    _error(bool(chosen), f"{where}: anchor has no aligned words")
    # The aligner's 20 ms grid can put both edges of a word at the same
    # measured instant. Animator retains that onset and its acoustic confidence.
    _error(chosen[0]["start"] <= chosen[0]["end"], f"{where}: invalid onset")
    return {
        "start": chosen[0]["start"],
        "end": chosen[-1]["end"],
        "confidence": min(word["confidence"] for word in chosen),
    }


def compile_timeline(plan: dict, alignment: dict, *, allow_weak_alignment: bool = False) -> dict:
    """Compile narration anchors to scene-local, integer frame events.

    The audio stage already pads scene ends to frame boundaries. Dependencies
    are checked, never repaired by silently moving an event away from speech.
    After all local confirmations, callers can retain measured weak anchors.
    This only changes the confidence gate and records each affected cue.
    """
    fps = plan["fps"]
    sample_rate = alignment["sample_rate"]
    _error(sample_rate == SAMPLE_RATE and fps == 25, "Wrong scene clock")
    _error(
        [s["id"] for s in alignment["scenes"]] == [s["id"] for s in plan["scenes"]],
        "Scene alignment order mismatch",
    )
    aligned_scenes = {scene["id"]: scene for scene in alignment["scenes"]}
    compiled = {key: deepcopy(value) for key, value in plan.items() if key != "scenes"}
    compiled["scenes"] = []
    global_frame = 0
    warnings = []
    for scene in plan["scenes"]:
        sid = scene["id"]
        _error(sid in aligned_scenes, f"{sid}: missing aligned audio")
        aligned = aligned_scenes[sid]
        _error(aligned.get("frame_count", 0) > 0, f"{sid}: invalid aligned frame count")
        frame_count = aligned["frame_count"]
        _error(
            abs(aligned["start_sample"] / sample_rate - global_frame / fps) < 1 / sample_rate,
            f"{sid}: audio and frame boundaries disagree",
        )
        utterances = {item["id"]: item for item in aligned["utterances"]}
        _error(
            [(u["id"], u["text"]) for u in aligned["utterances"]]
            == [(u["id"], u["text"]) for u in scene["narration"]],
            "Frozen speech mismatch",
        )
        if allow_weak_alignment is True:
            # A weak score is usable only with a real, monotonic measurement.
            # Times stay scene-local even when compiling the complete lesson.
            previous = 0.0
            for unit in aligned["utterances"]:
                # At a unit boundary (offset + duration) can exceed the next
                # exact sample offset by one floating-point rounding step.
                previous = max(0.0, math.nextafter(previous, -math.inf))
                for word in unit["words"]:
                    onset = _number(
                        word.get("start"), f"{sid} word start", previous, frame_count / fps
                    )
                    previous = _number(word.get("end"), f"{sid} word end", onset, frame_count / fps)
                    _number(word.get("confidence"), f"{sid} word confidence", 0, 1)
        out = deepcopy(scene)
        out.update(start_frame=global_frame, frame_count=frame_count, events=[])
        out["narration"] = deepcopy(aligned["utterances"])
        event_by_id = {}
        for cue in scene["cues"]:
            anchor = cue["anchor"]
            if "scene" in anchor:
                anchor_time = 0 if anchor["scene"] == "start" else frame_count / fps
                confidence = 1.0
                span = {"start": anchor_time, "end": anchor_time, "confidence": confidence}
            else:
                uid = anchor["utterance_id"]
                _error(uid in utterances, f"{cue['id']}: missing alignment for {uid}")
                span = _aligned_phrase(utterances[uid], anchor, cue["id"])
                confidence = span["confidence"]
                proof = aligned.get("point_confirmations", {}).get(cue["id"])
                if proof and proof["phrase"] == anchor["phrase"] and proof["original"] == span:
                    measured = proof["scene_pcm"]
                    if MIN_ANCHOR_CONFIDENCE <= measured["confidence"] <= 1 and all(
                        abs(measured[k] - span[k]) < 1 / sample_rate for k in ("start", "end")
                    ):
                        confidence = measured["confidence"]
                        span = {**span, "confidence": confidence}
                if confidence < MIN_ANCHOR_CONFIDENCE:
                    warning = f"{sid}/{cue['id']}: weak acoustic alignment ({confidence:.3f})"
                    if allow_weak_alignment is not True:
                        raise WeakAlignment(warning)
                    warnings.append(warning + ", retained measured timing")
                anchor_time = span[anchor.get("edge", "start")]
            seconds = anchor_time + cue["offset_seconds"]
            start = round(seconds * fps)
            end = start + round(cue["duration"] * fps)
            _error(start >= 0, f"{sid}/{cue['id']}: cue starts before the scene; increase lead_in")
            _error(
                start < frame_count and end < frame_count,
                f"{sid}/{cue['id']}: completion is outside encoded frames "
                f"0..{frame_count - 1}; increase tail_hold",
            )
            _error(
                cue["duration"] == 0 or end > start,
                f"{sid}/{cue['id']}: action shorter than one frame",
            )
            event = deepcopy(cue)
            event.update(start_frame=start, end_frame=end, anchor_span=span)
            out["events"].append(event)
            event_by_id[event["id"]] = event
        for event in out["events"]:
            for dependency in event["depends_on"]:
                _error(
                    event_by_id[dependency]["end_frame"] <= event["start_frame"],
                    f"{sid}/{event['id']}: starts before dependency {dependency} completes",
                )
        # Stable topological order: same-frame dependencies execute first, then
        # authored order resolves unrelated events without changing speech cues.
        author_index = {event["id"]: i for i, event in enumerate(out["events"])}
        remaining = {event["id"]: len(set(event["depends_on"])) for event in out["events"]}
        downstream = {event["id"]: [] for event in out["events"]}
        for event in out["events"]:
            for dependency in set(event["depends_on"]):
                downstream[dependency].append(event["id"])
        ready = [
            (event["start_frame"], author_index[event["id"]], event["id"])
            for event in out["events"]
            if remaining[event["id"]] == 0
        ]
        heapq.heapify(ready)
        ordered = []
        while ready:
            _, _, cid = heapq.heappop(ready)
            ordered.append(event_by_id[cid])
            for dependent in downstream[cid]:
                remaining[dependent] -= 1
                if remaining[dependent] == 0:
                    heapq.heappush(
                        ready,
                        (event_by_id[dependent]["start_frame"], author_index[dependent], dependent),
                    )
        _error(len(ordered) == len(out["events"]), f"{sid}: cyclic event dependencies")
        out["events"] = ordered
        compiled["scenes"].append(out)
        global_frame += frame_count
    compiled.update(
        frame_count=global_frame,
        duration=global_frame / fps,
        alignment_method=alignment["method"],
        warnings=warnings,
    )
    return compiled


def _beat_timing(scene: dict, alignment: dict) -> dict[str, tuple[float, float]]:
    words = alignment["words"]
    lexical = [word for word in words for _ in script_tokens(word["word"])]
    if [token for word in words for token in script_tokens(word["word"])] != script_tokens(
        scene["narration"]
    ):
        raise PlanError("Speech timestamps do not match the exact scene narration")
    starts = {}
    for beat in scene["beats"]:
        matches = phrase_matches(scene["narration"], beat["phrase"])
        if len(matches) != 1:
            raise PlanError("A narration cue is missing or ambiguous")
        first, last = matches[0]
        starts[beat["id"]] = (float(lexical[first]["start"]), float(lexical[last - 1]["end"]))
    return starts


def _region_norm_box(region: dict, element: dict) -> tuple[float, float, float, float] | None:
    """Return normalized (x1, y1, x2, y2) in 0..1000 from mask pixels, region box, or design bounds."""
    mask_path = region.get("mask")
    if mask_path:
        path = Path(mask_path)
        if path.is_file():
            try:
                with Image.open(path) as opened:
                    gray = opened.convert("L")
                    w, h = gray.size
                    bbox = gray.getbbox()
                if bbox and w > 0 and h > 0:
                    return (
                        bbox[0] / w * 1000.0,
                        bbox[1] / h * 1000.0,
                        bbox[2] / w * 1000.0,
                        bbox[3] / h * 1000.0,
                    )
            except OSError:
                pass
    for source in (region.get("box"), element.get("bounds")):
        if isinstance(source, dict) and all(k in source for k in ("x", "y", "width", "height")):
            x, y = float(source["x"]), float(source["y"])
            return (x, y, x + float(source["width"]), y + float(source["height"]))
    return None


def _label_graphic_affinity(
    text_box: tuple[float, float, float, float], graphic_box: tuple[float, float, float, float]
) -> float:
    """Lower score = tighter geometric label-to-graphic pairing on a staggered multi-graphic beat."""
    tx1, ty1, tx2, ty2 = text_box
    gx1, gy1, gx2, gy2 = graphic_box
    dx = max(gx1 - tx2, 0.0, tx1 - gx2)
    dy = max(gy1 - ty2, 0.0, ty1 - gy2)
    edge_dist = math.hypot(dx, dy)
    center_dist = math.hypot(
        (tx1 + tx2) / 2.0 - (gx1 + gx2) / 2.0, (ty1 + ty2) / 2.0 - (gy1 + gy2) / 2.0
    )
    aligned_bonus = 50.0 if (dx == 0.0 or dy == 0.0) else 0.0
    return edge_dist + 0.35 * center_dist - aligned_bonus


def _diagram_duration(bounds, speech, start, window, natural):
    """Spend a long explanation drawing its subject, without delaying any later cue."""
    if not bounds or window <= 3:
        return natural
    # Give a half-board drawing about five seconds if the speaker is still
    # explaining it. Tiny marks retain their normal speed. Reserve reading
    # time before the next phrase and never stretch into an unspoken tail.
    extent = max(bounds["width"], bounds["height"] * 9 / 16) / 1000
    spoken = max(
        (w["end"] - start for w in speech["words"] if start <= w["start"] < start + window),
        default=0,
    )
    return max(natural, min(10 * extent, window * 0.80, spoken))


def director_scene(
    scene: dict,
    design: dict,
    image: Path,
    regions: list[dict],
    speech: dict,
    *,
    fps: int,
    opening_warnings: list[str] | None = None,
    diagram_pacing: bool = False,
) -> dict:
    _error(fps == 25, "Invalid renderer frame rate")
    scene_fps = fps
    timings = _beat_timing(scene, speech)
    beats = {v["id"]: v for v in scene["beats"]}
    elements = {v["id"]: v for v in design["graphics"] + design["texts"]}
    is_v15 = scene.get("pipeline_version", 0) >= 15
    # A spoken label may have its own early beat. It cannot stand in for
    # the first illustration when enforcing the measured opening window.
    graphic_beats = {item["beat_id"] for item in design["graphics"]}
    starts = [timings[beat][0] for beat in graphic_beats if beat in timings]
    _error(bool(starts), "No graphic has a measured narration cue")
    for element, onset in (
        ("diagram", timings[scene["beats"][0]["id"]][0]),
        ("graphic", min(starts)),
    ):
        if onset > 2.5:
            if opening_warnings is None:
                raise PlanError(f"The first {element} begins too late in the actual narration")
            # The board and voice are frozen. Keep the real start rather than
            # moving a late drawing ahead of its spoken cue.
            opening_warnings.append(f"First {element} starts at {onset:.3f}s")
            break
    beat_durations = {}
    beat_graphic_schedule: dict[str, tuple[float, float]] = {}
    for index, beat in enumerate(scene["beats"]):
        start, end = timings[beat["id"]]
        is_last = index + 1 >= len(scene["beats"])
        next_start = (
            timings[scene["beats"][index + 1]["id"]][0] if not is_last else speech["duration"] + 0.2
        )
        if is_v15:
            max_window = max(1 / scene_fps, next_start - start - 2 / scene_fps)
            is_hold_beat = bool(scene.get("hold_beat_id")) and beat["id"] == scene.get(
                "hold_beat_id"
            )
            g_ids = list(beat.get("graphic_ids") or [])
            # Order base illustrations before connectors when a beat reveals multiple graphics.
            g_ids.sort(
                key=lambda gid: (
                    1 if elements.get(gid, {}).get("kind") in {"arrow", "leader_line"} else 0
                )
            )
            if len(g_ids) <= 1 or max_window < len(g_ids) * (2 / scene_fps):
                only_kind = (
                    elements.get(g_ids[0], {}).get("kind", "illustration")
                    if g_ids
                    else "illustration"
                )
                if only_kind in {"arrow", "leader_line"}:
                    natural = min(0.95, max(0.50, (end - start) * 0.85))
                elif is_hold_beat and max_window >= 2.6:
                    # Finish the pivotal "aha" drawing crisply so the settled visual holds cleanly
                    # for ~1.5-2.5s while narration lands the insight (static frames also encode faster).
                    natural = min(1.45, max(0.85, end - start), max_window * 0.42)
                elif max_window <= 4.0:
                    natural = min(2.2, max(1.05, end - start, max_window * 0.56))
                else:
                    natural = min(2.8, max(1.05, end - start, max_window * 0.52))
                if (
                    diagram_pacing
                    and len(g_ids) == 1
                    and only_kind == "illustration"
                    and not is_hold_beat
                ):
                    natural = _diagram_duration(
                        elements[g_ids[0]].get("bounds"), speech, start, max_window, natural
                    )
                dur = max(1 / scene_fps, min(max_window, natural))
                beat_durations[beat["id"]] = dur
                for gid in g_ids:
                    beat_graphic_schedule[gid] = (0.0, dur)
            else:
                k = len(g_ids)
                nats = [
                    0.65 if elements.get(gid, {}).get("kind") in {"arrow", "leader_line"} else 1.35
                    for gid in g_ids
                ]
                caps = [
                    0.95 if elements.get(gid, {}).get("kind") in {"arrow", "leader_line"} else 1.9
                    for gid in g_ids
                ]
                total_nat = sum(nats)
                if is_hold_beat and max_window >= 3.2:
                    active_span = min(
                        max_window * 0.52,
                        max(min(max_window * 0.45, total_nat), min(2.0, sum(caps))),
                    )
                else:
                    active_span = min(
                        max_window,
                        max(min(max_window, total_nat), min(max_window * 0.78, sum(caps))),
                    )
                beat_durations[beat["id"]] = active_span / k
                cursor = 0.0
                for gid, nat in zip(g_ids, nats, strict=True):
                    off = round(cursor, 4)
                    step = active_span * (nat / total_nat)
                    dur = max(1 / scene_fps, min(step, max_window - off))
                    beat_graphic_schedule[gid] = (off, dur)
                    cursor += dur
        else:
            # Natural drawing length, bounded by the next concept rather than by
            # proportional word counts. Speech itself is never stretched.
            beat_durations[beat["id"]] = max(
                1 / scene_fps, min(2.4, max(0.65, end - start), next_start - start - 1 / scene_fps)
            )
    regions_by_id = {region["id"]: region for region in regions}
    norm_boxes: dict[str, tuple[float, float, float, float] | None] = {}

    def _norm_box(rid: str) -> tuple[float, float, float, float] | None:
        if rid not in norm_boxes:
            reg = regions_by_id.get(rid)
            el = elements.get(rid)
            norm_boxes[rid] = _region_norm_box(reg, el) if (reg and el) else None
        return norm_boxes[rid]

    cues = []
    last_completion = 0.0
    lead = 0.2
    for region in regions:
        element = elements[region["id"]]
        beat_id = element["beat_id"]
        offset_seconds = 0.0
        if beat_id == "title":
            anchor, duration, start = {"scene": "start"}, 0, 0
        else:
            anchor = {
                "utterance_id": "narration",
                "phrase": beats[beat_id]["phrase"],
                "edge": "start",
            }
            if region["kind"] == "text":
                duration = 0
                # On staggered multi-graphic beats, align each non-title label to the start of the
                # specific graphic it names so labels never pop into blank space before their drawing.
                if is_v15:
                    g_ids = [
                        gid
                        for gid in (beats[beat_id].get("graphic_ids") or [])
                        if gid in beat_graphic_schedule
                    ]
                    distinct_offsets = {beat_graphic_schedule[gid][0] for gid in g_ids}
                    if len(distinct_offsets) > 1:
                        embedded = element.get("embedded_in", "")
                        if embedded and embedded in beat_graphic_schedule:
                            offset_seconds = beat_graphic_schedule[embedded][0]
                        else:
                            tbox = _norm_box(region["id"])
                            if tbox is not None:
                                ranked = []
                                for gid in g_ids:
                                    gbox = _norm_box(gid)
                                    if gbox is not None:
                                        ranked.append(
                                            (
                                                _label_graphic_affinity(tbox, gbox),
                                                beat_graphic_schedule[gid][0],
                                                gid,
                                            )
                                        )
                                if ranked:
                                    ranked.sort()
                                    best_score, best_off, _ = ranked[0]
                                    # Keep collective beat labels centered between two graphics on the earlier offset.
                                    earlier_close = [
                                        off
                                        for score, off, _ in ranked[1:]
                                        if off < best_off and score - best_score <= 40.0
                                    ]
                                    offset_seconds = (
                                        min(earlier_close) if earlier_close else best_off
                                    )
            elif region["id"] in beat_graphic_schedule:
                offset_seconds, duration = beat_graphic_schedule[region["id"]]
            else:
                duration = beat_durations[beat_id]
            start = timings[beat_id][0] + lead
        last_completion = max(last_completion, start + offset_seconds + duration)
        cues.append(
            {
                "id": "cue_" + region["id"],
                "region_id": region["id"],
                "action": "show" if region["kind"] == "text" else "reveal",
                "anchor": anchor,
                "duration": duration,
                "offset_seconds": offset_seconds,
                "depends_on": list(
                    dict.fromkeys(
                        "cue_" + element[endpoint] for endpoint in ("source_id", "destination_id")
                    )
                )
                if element.get("kind") == "arrow"
                else [],
            }
        )
    # A shared endpoint label can sit closest to the second of two staggered arrows.
    # Reveal it with the first arrow that needs it on the same spoken beat.
    freestanding = {text["id"] for text in design["texts"] if not text.get("embedded_in")}
    labels = {cue["id"]: cue for cue in cues if cue["region_id"] in freestanding}
    for cue in cues:
        for dependency in cue["depends_on"]:
            label = labels.get(dependency)
            if label is not None and label["anchor"] == cue["anchor"]:
                label["offset_seconds"] = min(label["offset_seconds"], cue["offset_seconds"])
    last_beat_is_hold = bool(scene.get("hold_beat_id")) and scene["beats"][-1]["id"] == scene.get(
        "hold_beat_id"
    )
    min_tail = 1.15 if (is_v15 and last_beat_is_hold) else 0.65
    tail = max(min_tail, last_completion - (lead + speech["duration"]) + 0.2)
    return {
        "id": scene["id"],
        "title": scene["title"],
        "learning_goal": scene["learning_goal"],
        "image": str(image.resolve()),
        "regions": regions,
        "cues": cues,
        "narration": [{"id": "narration", "text": scene["narration"], "pause_after": 0}],
        "lead_in": lead,
        "tail_hold": tail,
        "accuracy_notes": scene["accuracy_constraints"],
    }


def recovered_layout(scene, design, regions):
    parts = [r["_deferred_face"] for r in regions if "_deferred_face" in r]
    if not parts:
        return scene, design, regions
    graphics = {g["id"]: g for g in design["graphics"]}
    texts = {t["id"]: t for t in design["texts"]}
    beats = {b["id"]: dict(b) for b in scene["beats"]}
    extra = []
    for part in parts:
        rid, host_id, beat = part["id"], part["host_id"], part["beat_id"]
        if (
            rid in graphics
            or rid in texts
            or host_id not in graphics
            or beat not in beats
            or not part["text_ids"]
            or any(t not in texts or texts[t]["beat_id"] != beat for t in part["text_ids"])
        ):
            raise PlanError("Recovered source face lost its graphic or spoken letter cue")
        host = graphics[host_id]
        extra.append(
            {
                **host,
                "id": rid,
                "kind": "illustration",
                "beat_id": beat,
                "description": f"Enclosed original face of {host_id} behind its painted lettering.",
                "source_id": "",
                "destination_id": "",
                "arrow_route": "",
            }
        )
        beats[beat]["graphic_ids"] = [*beats[beat].get("graphic_ids", []), rid]
    clean = [{k: v for k, v in r.items() if k != "_deferred_face"} for r in regions]
    return (
        {**scene, "beats": list(beats.values())},
        {**design, "graphics": [*graphics.values(), *extra]},
        clean,
    )


def _acoustic_start_phrase(anchor: dict, aligned: dict, narration: str, cue_id: str) -> str:
    """Keep the spoken onset when only a later word in its cue has uncertain timing."""

    phrase = anchor["phrase"]
    if anchor.get("edge", "start") != "start":
        return phrase
    original = _aligned_phrase(aligned, anchor, cue_id)
    if original["confidence"] >= MIN_ANCHOR_CONFIDENCE:
        return phrase
    words = list(SCRIPT_WORD.finditer(phrase.replace("\u2019", "'")))
    for word in reversed(words[:-1]):
        prefix = phrase[: word.end()]
        candidate = {**anchor, "phrase": prefix}
        if len(phrase_matches(narration, prefix)) != 1:
            # A repeated word can still be a unique sentence opener, e.g.
            # "Choose the wide one. Wide it is." Bind that exact token in
            # the original utterance via the director's occurrence field.
            # Never choose an occurrence by acoustic score or proximity.
            full = phrase_matches(narration, phrase)
            if len(full) != 1:
                break
            tokens = list(SCRIPT_WORD.finditer(narration.replace("\u2019", "'")))
            starts = [
                i
                for i, _ in phrase_matches(narration, prefix)
                if i == 0 or narration[: tokens[i].start()].rstrip().endswith((".", "!", "?"))
            ]
            if starts != [full[0][0]] or starts[0] == 0:
                break
            start, _ = anchor_token_span(aligned["text"], anchor, cue_id)
            matches = phrase_matches(aligned["text"], prefix)
            if len(matches) != len(phrase_matches(narration, prefix)):
                break
            candidate["occurrence"] = next(i for i, (at, _) in enumerate(matches, 1) if at == start)
        acoustic = _aligned_phrase(aligned, candidate, cue_id)
        if (
            acoustic["start"] == original["start"]
            and acoustic["confidence"] >= MIN_ANCHOR_CONFIDENCE
        ):
            if "occurrence" in candidate:
                anchor["occurrence"] = candidate["occurrence"]
            return prefix
    return phrase  # Keep the original strict compilation failure for an unconfirmed onset.


def _spoken_labels(scene, design, cues, words, protected, fps):
    """Delay a standalone label to its own word inside the assigned beat.

    The director still controls the graphic's start and onset dependencies.
    Where there is no measured name, keep that original choice unchanged.
    """
    timings = _beat_timing(scene, {"words": words})
    starts = [t[0] for t in timings.values()]
    windows = dict(zip(timings, starts[1:] + [float("inf")], strict=True))
    by_id = {t["id"]: t for t in design["texts"]}
    endpoints = {dep for cue in cues for dep in cue["depends_on"]}
    for cue in cues:
        label = by_id.get(cue["region_id"])
        if (
            not label
            or label.get("embedded_in")
            or label["id"] in protected
            or cue["id"] in endpoints
            or label["beat_id"] not in timings
        ):
            continue
        text = label.get("text", "")
        if len(text) < 2:
            continue
        beat = label["beat_id"]
        start = timings[beat][0]
        end = windows[beat]
        window = [w for w in words if start <= w["start"] < end]
        # The code speaks the known transcript. Never match by proximity or a
        # partial syllable. Common spoken names of typeset formulas are exact.
        spoken = {"CO₂": "carbon dioxide", "H₂O": "water", "O₂": "oxygen"}.get(text, text)
        wanted = script_tokens(spoken)
        if not wanted:
            continue
        lexical = [(token, w) for w in window for token in script_tokens(w["word"])]
        for i, (token, word) in enumerate(lexical):
            if token != wanted[0] or [t for t, _ in lexical[i : i + len(wanted)]] != wanted:
                continue
            delta = word["start"] - start
            if (
                word.get("confidence", 0)
                and cue["offset_seconds"] < delta <= 30
                and word["start"] + 1 / fps < end
            ):
                cue["offset_seconds"] = round(delta, 4)
            break


def timed_scene(
    scene: dict,
    design: dict,
    image: Path,
    regions: list[dict],
    spoken: dict,
    aligned: dict,
    *,
    fps: int,
    opening_warnings: list[str] | None = None,
    diagram_pacing: bool = False,
) -> dict:
    """Bind measured words to their real utterance in the v2 director plan."""

    protected = {
        rid for region in regions for rid in region.get("_deferred_face", {}).get("text_ids", [])
    }
    scene, design, regions = recovered_layout(scene, design, regions)
    lead = spoken["lead_in"]
    words = [
        {**word, "start": word["start"] - lead, "end": word["end"] - lead}
        for item in aligned["utterances"]
        for word in item["words"]
    ]
    timing = {"words": words, "duration": aligned["utterances"][-1]["end"] - lead}
    result = director_scene(
        scene,
        design,
        image,
        regions,
        timing,
        fps=fps,
        opening_warnings=opening_warnings,
        diagram_pacing=diagram_pacing,
    )
    if diagram_pacing:
        _spoken_labels(scene, design, result["cues"], words, protected, fps)
    result.update(spoken)
    aligned_by_id = {item["id"]: item for item in aligned["utterances"]}
    for cue in result["cues"]:
        anchor = cue["anchor"]
        if "phrase" in anchor:
            matches = [
                u["id"] for u in spoken["narration"] if phrase_matches(u["text"], anchor["phrase"])
            ]
            if len(matches) != 1:
                raise PlanError(f"{cue['id']}: cue spans a narration boundary")
            anchor["utterance_id"] = matches[0]
            anchor["phrase"] = _acoustic_start_phrase(
                anchor, aligned_by_id[matches[0]], scene["narration"], cue["id"]
            )
    return result
