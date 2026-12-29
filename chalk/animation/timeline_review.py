"""Numerical, source-pixel review before encoding; never authors scene content.

The existing renderer builds a timing map once and caches it for rendering and
export QA. Diagnostic contact sheets contain resized inspection frames only;
they are not movie inputs and contain no replacement scene text or graphics.
"""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from ..storyboard.core import PlanError, json_hash
from .image_scene import ImageSceneError, ImageSceneRenderer, darkest_channel


def _save(path: Path, value: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def _contacts(renderer: ImageSceneRenderer) -> list[dict]:
    """Report substantive shared ink edges; geometry alone cannot prove a defect."""
    graphics = [region for region in renderer.regions if region["kind"] == "graphic"]
    labels = np.zeros(renderer.source.shape[:2], dtype=np.int16)
    for index, region in enumerate(graphics, 1):
        labels[renderer.masks[region["id"]]] = index
    count = len(graphics) + 1
    totals: dict[int, int] = {}
    strong = darkest_channel(renderer.source) < 220
    for a, b, dark in (
        (labels[:, :-1], labels[:, 1:], strong[:, :-1] & strong[:, 1:]),
        (labels[:-1, :], labels[1:, :], strong[:-1, :] & strong[1:, :]),
    ):
        selected = dark & (a > 0) & (b > 0) & (a != b)
        encoded = np.minimum(a[selected], b[selected]).astype(np.int32) * count + np.maximum(
            a[selected], b[selected]
        )
        pairs, lengths = np.unique(encoded, return_counts=True)
        for pair, length in zip(pairs, lengths, strict=True):
            totals[int(pair)] = totals.get(int(pair), 0) + int(length)
    events = {event["region_id"]: event for event in renderer.events}
    minimum = max(8, round(min(renderer.width, renderer.height) * 0.01))
    findings = []
    for pair, length in sorted(totals.items()):
        first, second = graphics[pair // count - 1]["id"], graphics[pair % count - 1]["id"]
        a, b = events[first], events[second]
        if length < minimum or (a["start_frame"], a["end_frame"]) == (
            b["start_frame"],
            b["end_frame"],
        ):
            continue
        findings.append(
            {
                "regions": [first, second],
                "shared_strong_ink_edges": length,
                "minimum_reported_edges": minimum,
                "cue_windows": [
                    [a["start_frame"], a["end_frame"]],
                    [b["start_frame"], b["end_frame"]],
                ],
                "severity": "review",
                "automatic_failure": False,
                "reason": "Differently timed graphics share a substantial ink edge. Inspect for a temporary white notch or cut outline; adjoining anatomy or connectors may also be intentional.",
            }
        )
    return findings


def _approved_faces(renderer, work, sid):
    """Match the current source and selectors against the local recovery and source receipts."""
    directory = (work / sid).resolve()
    approval = directory / "source-approval.json"
    if (
        directory.parent != work.resolve()
        or not approval.is_file()
        or any(work.glob(f"{sid}-timed-edge-review.*"))
    ):
        return []
    try:
        saved = json.loads(approval.read_text(encoding="utf-8"))
        source, evidence = saved["source"], saved["evidence"]
        image_name = source["image"]
        if (
            (work / image_name).resolve() != renderer.source_path
            or renderer.source_path.parent != directory
            or evidence[image_name] != renderer.source_sha
            or json_hash(source) != saved["source_sha256"]
        ):
            return []
        faces, normalized = [], []
        for entry in source["regions"]:
            region = dict(entry)
            if part := region.pop("_deferred_face", None):
                if (
                    not isinstance(part, dict)
                    or part["id"] != region["id"]
                    or region["kind"] != "graphic"
                    or not isinstance(part["host_id"], str)
                    or not isinstance(part["text_ids"], list)
                    or not all(isinstance(rid, str) for rid in part["text_ids"])
                ):
                    return []
                faces.append(part)
            if name := region.get("mask"):
                path = (work / name).resolve()
                if not path.is_relative_to(directory) or evidence[name] != renderer._mask_files.get(
                    path.relative_to(renderer.base).as_posix()
                ):
                    return []
                region["mask"] = path.relative_to(renderer.base).as_posix()
            normalized.append(region)
        if not faces or normalized != renderer.regions:
            return []
        # Receipts for earlier image revisions can coexist in the same job.
        revision = renderer.source_path.stem.removeprefix("scene-")
        if not revision.isdigit():
            return []
        for report in directory.glob(f"image-{revision}-regions-*-mask-repair.json"):
            data = report.read_bytes()
            if sha256(data).hexdigest() != evidence.get(
                report.relative_to(work.resolve()).as_posix()
            ):
                continue
            recovery = json.loads(data)
            if (
                recovery.get("method") == "local_boundary_recovery"
                and recovery.get("glyphs", {}).get("deferred_graphics") == faces
            ):
                return faces
    except (KeyError, TypeError, ValueError, OSError):
        pass  # Missing or stale evidence leaves the original visual-review flag in place.
    return []


def _certify_face(renderer, part):
    """Prove that each delayed fill is inside its own already-drawn closed rim."""
    host_id, face_id, text_ids = part["host_id"], part["id"], part["text_ids"]
    by_id = {r["id"]: r for r in renderer.regions}
    if (
        not text_ids
        or len(set(text_ids)) != len(text_ids)
        or any(not by_id.get(rid, {}).get("mask") for rid in [host_id, face_id, *text_ids])
        or any(by_id[rid]["kind"] != "graphic" for rid in (host_id, face_id))
        or any(by_id[rid]["kind"] != "text" for rid in text_ids)
    ):
        return None
    events = {event["region_id"]: event for event in renderer.events}
    host_event, face_event = events[host_id], events[face_id]
    cue = face_event["start_frame"]
    if (
        host_event["end_frame"] >= cue
        or not face_event.get("anchor", {}).get("phrase")
        or any(
            events[t]["start_frame"] != cue
            or events[t]["end_frame"] != cue
            or events[t].get("anchor") != face_event["anchor"]
            for t in text_ids
        )
    ):
        return None
    host, face = renderer.masks[host_id], renderer.masks[face_id]
    if renderer.timing[host].max() >= cue or renderer.timing[face].min() < cue:
        return None
    glyphs = np.zeros_like(face)
    for rid in text_ids:
        mask = renderer.masks[rid]
        if any(v != cue for v in (renderer.timing[mask].min(), renderer.timing[mask].max())):
            return None
        glyphs |= mask
    # Flood the complement of the early dark rim, with a white border to
    # ensure the outside is exactly one component. A notch connects to it.
    gray = cv2.cvtColor(renderer.source, cv2.COLOR_RGB2GRAY)
    rim = host & (gray < 135)
    _, spaces = cv2.connectedComponents(
        np.pad(~rim, 1, constant_values=True).view(np.uint8), connectivity=8
    )
    outside = spaces[0, 0]
    spaces = spaces[1:-1, 1:-1]
    cells = []
    for rid in text_ids:
        ids = np.unique(spaces[renderer.masks[rid]])
        if len(ids) != 1 or ids[0] in (0, outside) or ids[0] in cells:
            return None
        cells.append(ids[0])
    if set(np.unique(spaces[face])) != set(cells):
        return None
    for cell in cells:
        surface = spaces == cell
        deep = cv2.erode(surface.view(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)
        if (
            not np.any(deep & face)
            or np.any(deep & ~(face | glyphs))
            or np.any(deep & (gray < 110) & ~glyphs)
            or np.any(surface & renderer.content & ~(host | face | glyphs))
        ):
            return None
    return {
        "host_id": host_id,
        "face_id": face_id,
        "text_ids": text_ids,
        "closed_interiors": len(cells),
        "host_complete_frame": host_event["end_frame"],
        "face_and_text_cue_frame": cue,
        "source_sha256": renderer.source_sha,
        "method": "Hash-bound recovered masks, independently enclosed dark host rims, instant glyphs and deferred source pixels verified at playback resolution.",
    }


def _pixel_interval_counts(nonwhite, start, end, frames):
    """Count nonwhite pixels in [start, end) at each sampled frame, including invalid cue timings."""
    active = nonwhite & (start < end)
    if not active.any():
        return np.zeros(len(frames), dtype=np.intp)
    opened = np.searchsorted(np.sort(start[active]), frames, side="right")
    closed = np.searchsorted(np.sort(end[active]), frames, side="right")
    return opened - closed


def _scene_review(
    scene: dict,
    compiled: dict,
    work: Path,
    renderer_factory,
    *,
    write_contact_sheets: bool = True,
    renderer_instance=None,
) -> dict:
    width, height = compiled["size"]
    renderer = (
        renderer_instance
        if renderer_instance is not None
        else renderer_factory(
            scene,
            scene["events"],
            width,
            height,
            compiled["fps"],
            work,
            seed=compiled.get("seed", 0),
            cache_dir=work / "timing-cache",
        )
    )
    events = {event["region_id"]: event for event in scene["events"]}
    first_visible = np.full((height, width), renderer.completion_frame, dtype=np.int32)
    completed = np.full((height, width), renderer.completion_frame, dtype=np.int32)
    frames = {0, scene["frame_count"] - 1}
    regions, failures = [], []
    indices = {}
    for region in renderer.regions:
        rid, mask = region["id"], renderer.masks[region["id"]]
        event = events[rid]
        start, end = event["start_frame"], event["end_frame"]
        first_visible[mask], completed[mask] = start, end
        indices[rid] = np.flatnonzero(mask)
        times = renderer.timing[mask]
        exact = (
            bool(np.all(times == start))
            if region["kind"] == "text"
            else bool(np.all((times >= start) & (times <= end)))
        )
        if not exact:
            failures.append(f"{rid}: text is not instantaneous or graphic timing escapes its cue")
        # Tiny marks or one-frame cues cannot provide meaningful intermediate
        # drawings. A sizeable graphic with time to draw must have more than
        # one pixel-commit frame, or it has silently become an instant pop-in.
        inspect_progress = region["kind"] == "graphic" and end - start >= 3 and len(times) >= 16
        progressive = bool(np.min(times) < np.max(times)) if inspect_progress else None
        if progressive is False:
            failures.append(f"{rid}: graphic appears instantly despite a multi-frame drawing cue")
        sample_frames = {start, end, min(end + 1, scene["frame_count"] - 1)}
        if start > 0:
            sample_frames.add(start - 1)
        if region["kind"] == "text":
            sample_frames.add(min(start + 1, scene["frame_count"] - 1))
        else:
            sample_frames.update(
                start + round((end - start) * fraction) for fraction in (0.25, 0.5, 0.75)
            )
        frames.update(sample_frames)
        regions.append(
            {
                "id": rid,
                "kind": region["kind"],
                "source_pixels": int(mask.sum()),
                "cue_start_frame": start,
                "cue_end_frame": end,
                "exact_timing": exact,
                "progressive_graphic": progressive,
                "sample_frames": sorted(sample_frames),
                "samples": [],
            }
        )

    checks, contact_sheets = [], []
    thumbnail_size = (320, 180)
    sheet = None
    ordered_frames = sorted(frames)
    if write_contact_sheets:
        previous_visible = np.zeros((height, width), dtype=bool)
    else:
        nonwhite_source = darkest_channel(renderer.source) < 255
        # Each source pixel appears once at its integer timestamp. An early pixel is
        # premature from its appearance through the frame before its cue starts. A
        # late pixel is missing from cue completion until its actual appearance.
        premature_counts = _pixel_interval_counts(
            nonwhite_source, renderer.timing, first_visible, ordered_frames
        )
        incomplete_counts = _pixel_interval_counts(
            nonwhite_source, completed, renderer.timing, ordered_frames
        )
        timing_flat = renderer.timing.ravel()
        nonwhite_flat = nonwhite_source.ravel()
        expected = np.empty_like(renderer.source)
    for index, frame_number in enumerate(ordered_frames):
        if write_contact_sheets:
            frame = renderer.render_frame(frame_number)
            actual = np.asarray(frame)
            visible = np.any(actual != 255, axis=2)
            changed = np.any(actual != renderer.source, axis=2)
            premature = int(np.count_nonzero(visible & (first_visible > frame_number)))
            lost = int(np.count_nonzero(previous_visible & ~visible))
            previous_visible = visible
            foreign = int(np.count_nonzero(visible & changed))
            incomplete = int(np.count_nonzero(changed & (completed <= frame_number)))
            expected_visible = renderer.timing <= frame_number
            scheduling_errors = int(
                np.count_nonzero((changed & expected_visible) | (visible & ~expected_visible))
            )
        else:
            premature = int(premature_counts[index])
            incomplete = int(incomplete_counts[index])
            # Keep the full RGB audit independent of writing diagnostic PNGs. If
            # each sample matches the monotonic timing map exactly, it cannot
            # lose or introduce pixels. Use a separate compositor as the oracle.
            expected.fill(255)
            visible_mask = (renderer.timing <= frame_number).view(np.uint8)
            cv2.copyTo(renderer.source, visible_mask, expected)
            if not np.array_equal(renderer.render_rgb(frame_number), expected):
                raise PlanError(f"Sampled RGB frame {frame_number} differs from source timing")
            lost = foreign = scheduling_errors = 0
        passed = not any((premature, lost, foreign, incomplete, scheduling_errors))
        checks.append(
            {
                "frame": frame_number,
                "seconds": frame_number / compiled["fps"],
                "premature_pixels": premature,
                "lost_visible_pixels": lost,
                "foreign_or_moved_pixels": foreign,
                "missing_completed_pixels": incomplete,
                "timing_map_mismatch_pixels": scheduling_errors,
                "pass": passed,
            }
        )
        if not passed:
            failures.append(
                f"frame {frame_number}: source-pixel visibility or retention check failed"
            )
        for region in regions:
            if frame_number not in region["sample_frames"]:
                continue
            owned = indices[region["id"]]
            if write_contact_sheets:
                shown = int(np.count_nonzero(visible.ravel()[owned]))
            else:
                shown = int(
                    np.count_nonzero((timing_flat[owned] <= frame_number) & nonwhite_flat[owned])
                )
            region["samples"].append(
                {
                    "frame": frame_number,
                    "visible_pixels": shown,
                    "visible_fraction": shown / region["source_pixels"],
                }
            )
        if write_contact_sheets:
            if index % 16 == 0:
                sheet = Image.new("RGB", (thumbnail_size[0] * 4, thumbnail_size[1] * 4), "white")
                name = f"timeline-review-{scene['id']}-{index // 16 + 1:02}.png"
                contact_sheets.append({"path": name, "panels": []})
            column, row = index % 4, (index % 16) // 4
            sheet.paste(
                frame.resize(thumbnail_size, Image.Resampling.LANCZOS),
                (column * thumbnail_size[0], row * thumbnail_size[1]),
            )
            contact_sheets[-1]["panels"].append(
                {
                    "panel": index % 16 + 1,
                    "frame": frame_number,
                    "seconds": frame_number / compiled["fps"],
                }
            )
            if index % 16 == 15 or index == len(ordered_frames) - 1:
                sheet.save(work / contact_sheets[-1]["path"])

    identity = bool(
        np.array_equal(renderer.render_frame(scene["frame_count"] - 1), renderer.source)
    )
    if not identity:
        failures.append("Completed scene does not match the original full image")
    flags, certified = _contacts(renderer), []
    if flags and not failures:
        for part in _approved_faces(renderer, work, scene["id"]):
            matched = [
                item for item in flags if set(item["regions"]) == {part["id"], part["host_id"]}
            ]
            if matched and (proof := _certify_face(renderer, part)):
                flags.remove(matched[0])
                certified.append(
                    {**proof, "shared_strong_ink_edges": matched[0]["shared_strong_ink_edges"]}
                )
    return {
        "id": scene["id"],
        "pass": not failures,
        "failures": failures,
        "source_sha256": renderer.source_sha,
        "renderer_cache_key": renderer.cache_key,
        "exact_final_source_identity": identity,
        "regions": regions,
        "frames": checks,
        "shared_edge_review": flags,
        "certified_recovered_faces": certified,
        "contact_sheets": contact_sheets,
    }


def verify_timeline(
    compiled: dict,
    work: Path,
    *,
    renderer_factory=ImageSceneRenderer,
    report_path: Path | None = None,
    write_contact_sheets: bool = True,
    renderer_instance=None,
) -> dict:
    """Audit every cue and sampled source frame; write evidence and fail closed."""
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    review = {
        "version": 1,
        "pass": True,
        "scenes": [],
        "method": "Exact all-pixel timing invariants plus before/during/after cue frames, scene start, completed hold, retention and final source identity",
        "review_limits": "Pre-encode numerical checks cannot establish semantic mask correctness or scientific accuracy. Shared ink edges are review flags, not automatic defect classifications. Contact sheets are diagnostic only.",
    }
    for scene in compiled["scenes"]:
        try:
            result = _scene_review(
                scene,
                compiled,
                work,
                renderer_factory,
                write_contact_sheets=write_contact_sheets,
                renderer_instance=renderer_instance,
            )
        except (ImageSceneError, PlanError) as error:
            result = {"id": scene["id"], "pass": False, "failures": [str(error)]}
        review["scenes"].append(result)
        review["pass"] = review["pass"] and result["pass"]
        if not result["pass"]:
            break
    _save(report_path or work / "timeline-review.json", review)
    if not review["pass"]:
        raise PlanError(
            "Pre-render timeline review failed: " + "; ".join(review["scenes"][-1]["failures"][:3])
        )
    return review
