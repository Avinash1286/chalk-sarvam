"""Bind a frozen storyboard, Bulbul PCM and Saaras observations to Animator."""

import json
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

from ..cues import frame
from ..encode import FPS, HEIGHT, SAMPLE_RATE, WIDTH
from ..paid import digest
from ..run import RunError, _encode
from ..storyboard.core import PlanError, json_hash, script_tokens
from .image_scene import ImageSceneRenderer
from .timeline_review import verify_timeline
from .timing import (
    WeakAlignment,
    _aligned_phrase,
    compile_timeline,
    recovered_layout,
    timed_scene,
    validate_plan,
)


def aligned_scene(spoken: dict, track: dict) -> dict:
    """Partition the measured known text once, at frozen utterance boundaries.

    Saaras supplies timestamps without probabilities. Binary confidence marks
    direct onset evidence. Interpolated and split words take the original
    weak-alignment path without inventing an acoustic probability.
    """
    total = track["duration_samples"]
    count = frame(total)
    if (
        set(spoken) != {"id", "lead_in", "tail_hold", "narration"}
        or track["sample_rate"] != SAMPLE_RATE
        or count % 16
        or total != count * (SAMPLE_RATE // FPS)
        or spoken["lead_in"] != 0.2
        or spoken["tail_hold"] != 0.8
    ):
        raise PlanError("Invalid padded scene clock.")
    previous = round(spoken["lead_in"] * SAMPLE_RATE)
    latest = total - round(spoken["tail_hold"] * SAMPLE_RATE)
    # Use the measured audio interval, excluding only the appended AAC padding.
    voice_end = None
    if "voice_samples" in track:
        voice_end = previous + track["voice_samples"]
        if not previous < voice_end <= latest:
            raise PlanError("Narration length exceeds the reserved speech interval.")
        latest = voice_end
    source = iter(track["words"])
    utterances = []
    for line in spoken["narration"]:
        words, found = [], []
        expected = script_tokens(line["text"])
        while len(found) < len(expected):
            item = next(source, None)
            if item is None:
                raise PlanError("Speech ends before the frozen narration.")
            start, end = item["start_sample"], item["end_sample"]
            if not previous <= start < end <= latest:
                raise PlanError("Word timestamps leave the speech interval.")
            previous = end
            found.extend(script_tokens(item["text"]))
            words.append(
                {
                    "word": item["text"],
                    "start": start / SAMPLE_RATE,
                    "end": end / SAMPLE_RATE,
                    "confidence": 1.0 if item["source"] == "saaras" else 0.0,
                }
            )
        if not words or found != expected:
            raise PlanError("Word timings do not represent the frozen narration.")
        utterances.append(dict(line, start=words[0]["start"], end=words[-1]["end"], words=words))
    if not utterances or next(source, None) is not None:
        raise PlanError("Unmatched word timestamps.")
    if voice_end is not None:
        utterances[-1]["end"] = voice_end / SAMPLE_RATE
    return {
        "id": spoken["id"],
        "start_sample": 0,
        "end_sample": total,
        "frame_count": count,
        "duration": total / SAMPLE_RATE,
        "utterances": utterances,
    }


def _quantize_joins(scene: dict, aligned: dict) -> None:
    """Quantize touching strokes at their common boundary, keeping both onsets.

    On a multi-graphic beat the director rounds offsets to 100 microseconds.
    Independently rounding an endpoint's duration and its arrow's start can
    otherwise create a one-frame overlap. Never adjust authored overlaps or
    dependencies across spoken phrases; strict compilation still checks them.
    """
    by_id = {c["id"]: c for c in scene["cues"]}
    units = {u["id"]: u for u in aligned["utterances"]}
    for cue in scene["cues"]:
        anchor = cue["anchor"]
        for dep in cue["depends_on"]:
            prior = by_id[dep]
            if prior["action"] != "reveal" or prior["anchor"] != anchor:
                continue
            gap = cue["offset_seconds"] - prior["offset_seconds"] - prior["duration"]
            if abs(gap) > 0.000101:
                continue
            unit = units[anchor["utterance_id"]]
            onset = _aligned_phrase(unit, anchor, dep)["start"]
            start = round((onset + prior["offset_seconds"]) * FPS)
            stop = round((onset + cue["offset_seconds"]) * FPS)
            if 0 < stop - start == round(prior["duration"] * FPS) - 1:
                prior["duration"] = (stop - start) / FPS


def _timeline(root, script, design, png, regions, spoken, aligned, voice):
    opening_warnings = []
    scene = timed_scene(
        script,
        design,
        png,
        regions,
        spoken,
        aligned,
        fps=FPS,
        opening_warnings=opening_warnings,
        diagram_pacing=True,
    )
    _quantize_joins(scene, aligned)
    plan = validate_plan(
        {
            "schema_version": 2,
            "title": script["title"],
            "fps": FPS,
            "size": [WIDTH, HEIGHT],
            "seed": 7,
            "voice": voice,
            "background": "#FFFFFF",
            "scenes": [scene],
        },
        base_dir=root,
    )
    scene = plan["scenes"][0]
    for item, key in [(scene, "image"), *((r, "mask") for r in scene["regions"] if "mask" in r)]:
        item[key] = Path(item[key]).resolve().relative_to(root).as_posix()
    alignment = {
        "sample_rate": SAMPLE_RATE,
        "method": "saaras-known-transcript",
        "scenes": [aligned],
    }
    try:
        timeline = compile_timeline(plan, alignment)
    except WeakAlignment:
        timeline = compile_timeline(plan, alignment, allow_weak_alignment=True)
    return timeline, opening_warnings


def _learning_map(renderer, design, scene, review):
    """Expose measured masks, original spoken beat ids and actual reveal times to Ask Chalk."""
    elements = {e["id"]: e for e in design["graphics"] + design["texts"]}
    parts, assignment, members, events = [], {}, {}, []
    for event in renderer.events:
        rid = event["region_id"]
        item = elements[rid]
        mask = renderer.masks[rid]
        x, y, w, h = cv2.boundingRect(mask.view(np.uint8))
        text = event["action"] == "show"
        part = dict(
            id=rid,
            kind="text" if text else "graphic",
            box=[x, y, x + w, y + h],
            pixels=int(np.count_nonzero(mask)),
        )
        if text:
            part.update(text=item["text"], title=item["relative_size"] == "title")
        else:
            assignment[rid] = item["beat_id"]
        members[rid] = [rid]
        parts.append(part)
        events.append(dict(event, beat_id=item["beat_id"]))
    signature = digest(_encode([scene["sha256"], parts, events]))
    selection = dict(signature=signature, assignment=assignment, anchors={})
    if review is not None and review != selection:
        raise RunError("Review does not match the frozen scene and cue timing.")
    return parts, events, members, selection


def prepare(directory, scene, director, track, root, cache, review, voice):
    """Map the checked source once, compile its original cues, then verify every pixel."""
    from .mapping import render_layout
    from .ownership import assign

    board = json.loads((directory / "board.json").read_bytes())
    spoken = json.loads((directory / "spoken.json").read_bytes())
    selectors = json.loads((directory / "selectors.json").read_bytes())
    if (
        selectors["source_sha256"] != scene["sha256"]["image/board.png"]
        or selectors["board_sha256"] != scene["sha256"]["board.json"]
    ):
        raise PlanError("Image measurements belong to a different scene.")
    approved = board["scene"]
    if (
        not scene["id"] == approved["id"] == spoken["id"]
        or approved["narration"] != director["script"]
        or " ".join(u["text"] for u in spoken["narration"]) != approved["narration"]
        or [b["id"] for b in approved["beats"]] != [c["beat_id"] for c in track["cues"]]
    ):
        raise PlanError("Board and spoken scene disagree.")
    aligned = aligned_scene(spoken, track)
    root = root.resolve()
    root.mkdir()
    png, regions, ownership = assign(
        board,
        directory / "image" / "board.png",
        root,
        annotation=selectors["annotation"],
        artwork_feedback=selectors.get("artwork_feedback"),
        selector_attempted=bool(selectors.get("selector_turns")),
    )
    if (
        ownership["source_sha256"] != selectors["source_sha256"]
        or ownership["board_sha256"] != json_hash(board)
        or not ownership["all_source_ink_owned"]
        or not ownership["final_source_identity"]
    ):
        raise PlanError("Incomplete source ownership.")
    script, design = render_layout(board, regions, ownership)
    # timed_scene needs the original face metadata to keep recovered labels on their fill cue.
    timeline, opening = _timeline(root, script, design, png, regions, spoken, aligned, voice)
    compiled = timeline["scenes"][0]
    renderer = ImageSceneRenderer(
        compiled,
        compiled["events"],
        WIDTH,
        HEIGHT,
        FPS,
        root,
        seed=7,
        cache_dir=cache / "maps",
        trace_cache_dir=cache / "traces",
    )
    audit = verify_timeline(timeline, root, write_contact_sheets=False, renderer_instance=renderer)
    _, design, _ = recovered_layout(script, design, regions)
    parts, events, members, selection = _learning_map(renderer, design, scene, review)
    planned = Counter(t["text"] for t in design["texts"])
    found = Counter(p["text"] for p in parts if p["kind"] == "text")
    summary = dict(
        id=scene["id"],
        start_frame=frame(scene["start_sample"]),
        frame_count=timeline["frame_count"],
        source_sha256=scene["sha256"]["image/board.png"],
        heading_shift_px=0,
        heading_offset_output_px=ownership.get("heading_placement", {}).get("offset_px"),
        unlocated_words=list((planned - found).elements()),
        mode="reviewed" if review is not None else ownership["method"],
        events=events,
        members=members,
        parts=parts,
        delayed_fills={
            p["host_id"]: p["face_id"] for p in audit["scenes"][0]["certified_recovered_faces"]
        },
        checks=renderer.manifest(),
        engine_version="animator-v17.5",
        opening_warnings=opening,
        alignment_warnings=timeline["warnings"],
        timeline_review=audit["scenes"][0],
        mapping_warnings=ownership["warnings"],
        mask_hashes=ownership["mask_hashes"],
    )
    return renderer, summary, selection, track, (WIDTH, HEIGHT)
