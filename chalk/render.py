"""Convert an immutable narrated lesson to a verified single-pass MP4."""

import json
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import httpx
import numpy as np
from PIL import Image

from . import speech, vision
from .animation import ImageSceneError, ImageSceneRenderer
from .assets import _exclusive, bind_scene, scene_artifacts
from .cues import frame, scene_map, schedule
from .encode import FPS, HEIGHT, SAMPLE_RATE, WIDTH, encode_video, verify_video
from .grounding import align_stacked_labels, apply_review, host_for, local_assignment, word_anchors
from .languages import DEFAULT_VOICE
from .paid import digest
from .pruna import _verify_png
from .regions import measure
from .run import RunError, _encode, _save, run_directory
from .stream_encode import SegmentHandler, encode_stream


def _verify_scene(assets, scene, pcm):
    base = assets / scene["id"]
    for name in scene_artifacts(scene):
        if digest((base / name).read_bytes()) != scene["sha256"][name]:
            raise RunError(f"{scene['id']} has a changed asset. Restore the original.")
    clip = pcm[2 * scene["start_sample"] : 2 * scene["end_sample"]]
    if speech.read_pcm((base / "narration.wav").read_bytes()) != clip:
        raise RunError("The scene voiceover does not match the assembled track.")


def _audio(assets, lesson):
    wav = (assets / "lesson.wav").read_bytes()
    if digest(wav) != lesson["audio_sha256"]:
        raise RunError("The assembled voiceover has changed.")
    return speech.read_pcm(wav)


def _inputs(assets):
    """Check each scene against its manifest and the continuous narration before rendering."""
    m = json.loads((assets / "manifest.json").read_bytes())
    if m["version"] != 1 or m["sample_rate"] != SAMPLE_RATE or not m["scenes"]:
        raise RunError("Expected a complete Stage 2 lesson.")
    pcm = _audio(assets, m)
    offset = 0
    for i, scene in enumerate(m["scenes"], 1):
        if (
            scene["id"] != f"s{i:02}"
            or scene["start_sample"] != offset
            or scene["duration_samples"] <= 0
            or scene["end_sample"] != offset + scene["duration_samples"]
        ):
            raise RunError("The scene order or audio timeline has changed.")
        _verify_scene(assets, scene, pcm)
        offset = scene["end_sample"]
    if offset != m["duration_samples"] or len(pcm) != offset * 2:
        raise RunError("The duration does not match the narration.")
    return m


def _scene_data(base, scene):
    director = json.loads((base / "director.json").read_bytes())
    track = json.loads((base / "timing.json").read_bytes())
    if (
        director["id"] != scene["id"]
        or track["duration_samples"] != scene["duration_samples"]
        or track["sample_rate"] != SAMPLE_RATE
        or len(track["cues"]) != len(director["beats"])
    ):
        raise RunError("The saved illustration and voice timings do not agree.")
    last = 0
    for cue, beat in zip(track["cues"], director["beats"], strict=True):
        if (
            cue["beat_id"] != beat["id"]
            or cue["phrase"] != beat["phrase"]
            or not last <= cue["start_sample"] < cue["end_sample"] <= track["duration_samples"]
            or any(
                not cue["start_sample"] <= label["start_sample"] < cue["end_sample"]
                for label in cue["labels"]
            )
        ):
            raise RunError("Bad cue order or label outside the spoken phrase.")
        last = cue["end_sample"]
    return director, track


def _embedded_lettering(board, host, core, gray, result, event_index, fill):
    """Keep tinted antialiasing with its word inside a deferred pastel wash."""
    projected = None
    for i, part in enumerate(board.parts, 1):
        if part["kind"] != "text" or part.get("title"):
            continue
        x, y, r, b = part["box"]
        a = np.s_[max(0, y - 3) : b + 3, max(0, x - 3) : r + 3]
        word = board.owner[a] == i
        near = cv2.dilate(word.view(np.uint8), np.ones((5, 5), np.uint8)).view(bool)
        fringe = near & ~word
        if not np.any(fringe & core[a]):
            continue
        # Only touch isolated lettering. A neighboring line or a second
        # object at the rim must keep its original stroke timing.
        outer = cv2.dilate(near.view(np.uint8), np.ones((3, 3), np.uint8)).view(bool) & ~near
        if not host[a][fringe | outer].all() or not outer.any() or (gray[a][outer] < 190).any():
            continue
        if projected is None:
            # Lanczos can create a dark edge one sample beyond native ink.
            # Project the final dark samples back through the same nearest-
            # neighbor transform used by the renderer for ownership masks.
            size = (WIDTH, HEIGHT)
            source = Image.fromarray(board.pixels).resize(size, Image.Resampling.LANCZOS)
            dark = np.asarray(source.convert("L")) < 190

            def samples(length, count):
                indices = Image.fromarray(np.arange(length, dtype=np.int32)[None, :])
                return np.asarray(indices.resize((count, 1), Image.Resampling.NEAREST))[0]

            rows, columns = samples(gray.shape[0], HEIGHT), samples(gray.shape[1], WIDTH)
            projected = np.zeros_like(gray, dtype=bool)
            y_out, x_out = np.where(dark)
            projected[rows[y_out], columns[x_out]] = True
        result[a][fringe] = fill
        result[a][fringe & projected[a]] = event_index[part["id"]]


def _mask_owners(board, events, members):
    """Keep outlines readable without painting holes around later interior details."""
    # Convert native part IDs to disjoint render events in one pass.
    event_index = {pid: i for i, e in enumerate(events, 1) for pid in members[e["region_id"]]}
    lookup = np.array([0, *(event_index[p["id"]] for p in board.parts)], dtype=np.int32)
    result = lookup[board.owner]
    graphics = [p for p in board.parts if p["kind"] == "graphic"]
    delayed = {}
    for part in graphics:
        host = host_for(part, graphics)
        if not host or host["pixels"] < 4000:
            continue
        x, y, r, b = part["box"]
        a, c, u, v = host["box"]
        if min(x - a, y - c, u - r, v - b) < 6:
            continue  # A mark touching the outline is not an enclosed detail.
        pid = host["id"]
        idx = event_index[part["id"]]
        if idx > event_index[pid]:
            delayed[pid] = max(idx, delayed.get(pid, 0))
    fills = {}
    if delayed:
        gray = cv2.cvtColor(board.pixels, cv2.COLOR_RGB2GRAY)
        r, g, b = cv2.split(board.pixels)
        spread = cv2.subtract(cv2.max(cv2.max(r, g), b), cv2.min(cv2.min(r, g), b))
        dark = (gray < 135) & (spread < 55)
        for i, p in enumerate(board.parts, 1):
            idx = delayed.get(p["id"])
            if idx is None:
                continue
            native = board.owner == i
            # Keep the ink on its own cue and defer just the pastel wash.
            core = native & dark
            rim = cv2.dilate(core.view(np.uint8), np.ones((3, 3), np.uint8)).view(bool)
            if core.sum() < 64 or (native & ~rim & (gray < 240)).sum() < 64:
                continue
            result[native & ~rim] = idx
            _embedded_lettering(board, native, core, gray, result, event_index, idx)
            fills[p["id"]] = events[idx - 1]["region_id"]
    return result, fills


def _stage(board, folder, count, events, members):
    """Materialize lossless full-canvas masks, addressed only by internal IDs."""
    folder.mkdir()
    Image.fromarray(board.pixels).save(folder / "board.png", compress_level=1)
    regions = []
    owners, fills = _mask_owners(board, events, members)
    for i, event in enumerate(events, 1):
        rid = event["region_id"]
        mask_name = rid + ".png"
        owned = owners == i
        Image.fromarray(owned).save(folder / mask_name, compress_level=1)
        regions.append(
            dict(id=rid, kind="text" if event["action"] == "show" else "graphic", mask=mask_name)
        )
    return {"image": "board.png", "frame_count": count, "regions": regions}, fills


def _render_scene(
    assets, scene, work, cache, review, key, client, *, reveal_version=None, voice=DEFAULT_VOICE
):
    scene_id = scene["id"]
    directory = assets / scene_id
    director, track = _scene_data(directory, scene)
    if "board.json" in scene["sha256"]:
        from .animation.production import prepare

        if client is not None:
            raise RunError("This board already has frozen image measurements.")
        return prepare(directory, scene, director, track, work / scene_id, cache, review, voice)
    if reveal_version is not None:
        # For paired offline measurements. Never modify the saved director.
        director["reveal_version"] = reveal_version
    raw = _verify_png((directory / "image" / "board.png").read_bytes())
    layered = director.get("reveal_version", 1) >= 2
    with Image.open(BytesIO(raw)) as image:
        board = measure(image, track, layered=layered)
    if layered:
        align_stacked_labels(board.parts, director["beats"], board.pixels.shape[1::-1])
    graphics = [part for part in board.parts if part["kind"] == "graphic"]
    signature = digest(_encode([scene["sha256"], board.parts, digest(board.owner.tobytes())]))
    prompt = json.loads((directory / "prompt.json").read_bytes())
    palette = prompt.get("palette_for_visible_features_only", {})
    if client is not None and review is None:
        assignment = vision.assign(
            client=client,
            key=key,
            directory=assets.parent / "vision" / scene_id,
            board=raw,
            director=director,
            candidates=graphics,
        )
        mode = "cerebras"
    else:
        assignment = local_assignment(
            graphics, director, palette, board.pixels.shape[1::-1], board.parts
        )
        mode = "local" if review is None else "reviewed"
    assignment = apply_review(assignment, review, signature, {b["id"] for b in director["beats"]})
    anchors = (
        review.get("anchors", {}) if review else word_anchors(graphics, assignment, track, palette)
    )
    count, events, members = schedule(
        board,
        track,
        scene["start_sample"],
        assignment,
        anchors,
        director=director,
    )
    folder = work / scene_id
    staged, fills = _stage(board, folder, count, events, members)
    # Each mask is read just once. Do not retain native and resized
    # copies of every mask while computing the drawing paths.
    size, parts, shift = board.pixels.shape[1::-1], board.parts, board.shift
    del board, raw
    renderer = ImageSceneRenderer(
        staged,
        events,
        WIDTH,
        HEIGHT,
        FPS,
        folder,
        cache_dir=cache / "maps",
        trace_cache_dir=cache / "traces",
    )
    check = renderer.manifest()
    if not check["final_frame_equals_resized_source"]:
        raise RunError("The final drawing differs from its staged board.")
    expected = Counter(label["text"] for c in track["cues"] for label in c["labels"])
    found = Counter(p["text"] for p in parts if p["kind"] == "text" and not p["title"])
    missing = list((expected - found).elements())
    title = next((p["id"] for p in parts if p.get("title")), None)
    if track["heading"]["text"] and not title:
        missing.insert(0, track["heading"]["text"])
    centered = None
    if title:
        mask = renderer.masks[title]
        area = np.s_[:, :]
        origin = 0
        if layered:
            # Expansion assigns paper specks to their nearest mark. Measure
            # only the painted title, never remote specks that share its owner.
            x, y, right, bottom = next(p["box"] for p in parts if p["id"] == title)
            w, h = size
            origin = max(0, x * WIDTH // w - 1)
            area = np.s_[
                max(0, y * HEIGHT // h - 1) : bottom * HEIGHT // h + 2,
                origin : right * WIDTH // w + 2,
            ]
        columns = origin + np.flatnonzero(
            (mask[area] & (renderer.source[area].max(axis=2) < 160)).any(axis=0)
        )
        if columns.size:
            centered = float((columns[0] + columns[-1] + 1 - WIDTH) / 2)
    summary = dict(
        id=scene_id,
        start_frame=frame(scene["start_sample"]),
        frame_count=count,
        source_sha256=scene["sha256"]["image/board.png"],
        heading_shift_px=shift,
        heading_offset_output_px=centered,
        unlocated_words=missing,
        mode=mode,
        events=events,
        members=members,
        delayed_fills=fills,
        parts=parts,
        checks=check,
    )
    selection = dict(signature=signature, assignment=assignment, anchors=anchors)
    return renderer, summary, selection, track, size


def render(
    *,
    root: Path,
    run_id: str,
    threads: int = 2,
    review_path: Path | None = None,
    client: httpx.Client | None = None,
    key: str = "",
    on_segment: SegmentHandler | None = None,
    on_scene: Callable[..., None] | None = None,
    on_playable: Callable[[], None] | None = None,
    live: tuple[dict, dict[str, Future[dict]]] | None = None,
) -> dict:
    run = run_directory(root, run_id)
    assets = run / "assets"
    if live is None and not (assets / "manifest.json").is_file():
        raise RunError("Finish the lesson assets before rendering.")
    if threads < 1 or (review_path and client is not None):
        raise RunError("Use a positive thread count and choose either vision or a review file.")
    started = time.perf_counter()
    try:
        # The active producer already owns the asset lock. The video lock
        # also excludes a simultaneous replay after that producer finishes.
        with (
            nullcontext() if live else _exclusive(run),
            _exclusive(run, ".video.lock"),
            TemporaryDirectory(dir=run) as tmp,
        ):
            work = Path(tmp)
            if live:
                lesson, committed = live
                if not lesson.get("incremental"):
                    pcm = _audio(assets, lesson)
            else:
                lesson = _inputs(assets)
            review = json.loads(review_path.read_bytes()) if review_path else {}
            if not isinstance(review, dict) or (
                review_path
                and (
                    review.keys() != {s["id"] for s in lesson["scenes"]}
                    or any(not isinstance(row, dict) for row in review.values())
                )
            ):
                raise RunError("Provide one review entry per scene.")
            samples = lesson["duration_samples"]
            count = frame(samples)
            cache = run / "render-cache"
            reports = []
            selections = {}

            def prepare(scene, local_audio=None):
                sid = scene["id"]
                if local_audio is not None:
                    _verify_scene(assets, scene, local_audio)
                elif live:
                    scene = bind_scene(scene, committed[sid].result())
                    _verify_scene(assets, scene, pcm)
                begin = time.perf_counter()
                renderer, summary, selection, track, size = _render_scene(
                    assets,
                    scene,
                    work,
                    cache,
                    review.get(sid),
                    key,
                    client,
                    voice=lesson.get("settings", {}).get("voice", DEFAULT_VOICE),
                )
                summary["prepare_seconds"] = round(time.perf_counter() - begin, 3)
                return renderer.frames(), summary, selection, track, size

            def frames(ahead=None):
                # While streaming, trace just the next board during this board's
                # encode. The offline command keeps its single-board RAM limit.
                scenes = lesson["scenes"]
                pending = None
                for i, scene in enumerate(scenes):
                    prepared = pending.result() if pending else prepare(scene)
                    sequence, summary, selection, track, size = prepared
                    del prepared
                    pending = None
                    if ahead and i + 1 < len(scenes):
                        pending = ahead.submit(prepare, scenes[i + 1])
                    reports.append(summary)
                    selections[scene["id"]] = selection
                    if on_scene:
                        on_scene(
                            summary["start_frame"],
                            scene_map(scene, track, summary, size, lesson.get("settings")),
                        )
                    yield from sequence
                    del sequence

            out = work / "lesson.mp4"
            audio = assets / "lesson.wav"
            packet_check = None
            if lesson.get("settings", {}).get("pipeline") == "v15":
                from .incremental import completed_slots, publish

                slots = committed if live else completed_slots(lesson)
                reports, selections, samples, audio_sha, packet_check = publish(
                    work,
                    assets,
                    lesson["settings"],
                    slots,
                    threads,
                    prepare,
                    on_scene,
                    on_segment,
                    on_playable,
                    samples / SAMPLE_RATE,
                )
                if "audio_sha256" in lesson and lesson["audio_sha256"] != audio_sha:
                    raise RunError("Published clips disagree with the verified narration.")
                count = frame(samples)
            elif on_segment is None:
                encode_video(out, frames(), audio, frame_count=count, threads=threads)
            else:
                with ThreadPoolExecutor(max_workers=1) as ahead:
                    encode_stream(
                        out,
                        frames(ahead),
                        audio,
                        frame_count=count,
                        threads=threads,
                        on_segment=on_segment,
                    )
            encoded = time.perf_counter()
            metrics = verify_video(
                out,
                frame_count=count,
                duration_samples=samples,
                sample_rate=SAMPLE_RATE,
                scene_starts=tuple(s["start_frame"] for s in reports) if packet_check else (0,),
            )
            result = dict(
                **metrics,
                seconds=samples / SAMPLE_RATE,
                encode_including_setup_seconds=round(encoded - started, 3),
                decode_check_seconds=round(time.perf_counter() - encoded, 3),
                video_sha256=digest(out.read_bytes()),
                audio_sha256=audio_sha if packet_check else lesson["audio_sha256"],
                **({"stream_copy": packet_check} if packet_check else {}),
                scenes=reports,
            )
            # Publish only after all audio and video timestamps and all frame counts agree.
            (run / "render.json").unlink(missing_ok=True)
            out.replace(run / "lesson.mp4")
            _save(run / "assignment.json", _encode(selections))
            _save(run / "render.json", _encode(result))
            return result
    except (
        ImageSceneError,
        cv2.error,
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        AttributeError,
        OSError,
    ) as exc:
        raise RunError("Could not render the saved lesson. Check the media and cue map.") from exc
