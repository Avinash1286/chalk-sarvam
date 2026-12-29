"""Encode ready boards independently. Only a contiguous prefix may be heard."""

import math
import time
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor
from queue import Queue

from . import speech
from .animation.stream_checks import verify_encoded_scene_fast, verify_export_stream_copy
from .animation.stream_media import IncrementalSceneStream, prepare_aac
from .animation.video_encoding import encode_stream_frames
from .cues import frame, scene_map
from .encode import FPS, GOP, HEIGHT, SAMPLE_RATE, WIDTH
from .paid import digest
from .playback import ready_for_playback
from .run import RunError
from .stream_progress import Forecast, Milestone, SceneSlots

_OPENERS = frozenset(("s01", "s02"))


def _next_clip(waiting, launched, *, opening_complete=False, active=0):
    """Keep a free encoder for each outstanding opening board."""
    sid = min(waiting)
    if sid not in _OPENERS and not _OPENERS.issubset(launched):
        # After scene one is published, a delayed second direction can leave
        # both encoders idle for tens of seconds. Use just one for scene three
        # while keeping the other immediately available for scene two.
        if not (opening_complete and "s01" in launched and active == 0 and sid == "s03"):
            return None
    return sid


def _opening_ready(progress, verified, now):
    """Check two deadlines independently: scene 1's tail and every later cut.

    The first three segments come directly from the encoder. After that, we
    must wait for the *whole* remaining clip and its checks before another
    segment can arrive. A partial scene never becomes a completed record.
    """
    if not 2 <= len(verified) <= 3:
        return False
    first, *later = progress["scenes"]
    if first["stage"] != "encoding" or (
        later and later[0]["stage"] not in {"encoding", "verifying", "publishing"}
    ):
        return False
    elapsed = verified[-1] - first["since"]
    latest = verified[-1] - verified[-2]
    lag = now - verified[-1]
    duration = first["duration"]
    segment = GOP / FPS
    buffered = len(verified) * segment
    if (
        not all(math.isfinite(t) for t in (elapsed, latest, lag, duration))
        or not 0 < latest < elapsed
        or duration <= buffered
        or lag < 0
    ):
        return False
    # Charge at least the slower of average/most recent production, including
    # the AAC and TS checks. Never credit a stall as extra render progress.
    cost = max(elapsed / len(verified), latest)
    tail = (duration - buffered) * cost / segment
    if lag > cost or tail * 1.25 + 4 > buffered:
        return False
    # Scene 2 is due at the measured cut, not at the end of this GOP. Only
    # the forecast gets a prefix marker. Finalization still requires all clips.
    forecast = {"input": {"fps": FPS}, "records": {"0": {"frame_count": len(verified) * GOP}}}
    return ready_for_playback(progress, forecast, 1, duration, now)


def completed_slots(lesson):
    slots = {}
    for scene in lesson["scenes"]:
        slot = Future()
        slot.set_result(scene)
        slots[scene["id"]] = slot
    return slots


def publish(
    work, assets, settings, slots, threads, prepare, on_scene, on_segment, on_playable, target
):
    ids = list(slots)
    if ids != [f"s{i:02}" for i in range(1, len(ids) + 1)]:
        raise RunError("Invalid scene sequence.")
    stream = IncrementalSceneStream(work, ids, FPS)
    live = isinstance(slots, SceneSlots)
    events = slots.events if live else Queue()
    ready = {}
    selections = {}
    reports = []
    pcm = bytearray()
    delivered = 0
    verified = []
    started = time.monotonic()
    stages = {sid: dict(id=sid, stage="queued", since=started) for sid in ids}
    progress = dict(scenes=list(stages.values()), started=started, target_seconds=target)
    if live:
        progress["forecast"] = Forecast(slots.profile)

    def admit():
        nonlocal on_playable
        if not on_playable:
            return
        now = time.monotonic()
        if reports:
            safe = ready_for_playback(
                progress,
                {"input": {"fps": FPS}, "records": stream.records},
                len(reports),
                len(pcm) / (2 * SAMPLE_RATE),
                now,
            )
        else:
            safe = _opening_ready(progress, verified, now)
        if safe:
            on_playable()
            on_playable = None

    def clip_for(sid, scene):
        if scene["id"] != sid or "board.json" not in scene["sha256"]:
            raise RunError("Unexpected committed scene.")
        scene = dict(scene, start_sample=0, end_sample=scene["duration_samples"])
        if live:
            slots.mark(sid, "preparing")
        source = assets / sid / "narration.wav"
        audio = speech.read_pcm(source.read_bytes())
        if len(audio) != scene["duration_samples"] * 2:
            raise RunError("Invalid scene duration.")
        aac = work / f"{sid}.m4a"
        with prepare_aac(source, aac):
            sequence, summary, selection, track, size = prepare(scene, audio)
        events.put((sid, "encoding", time.monotonic()))
        clip = work / f"{sid}.mp4"
        begin = time.perf_counter()

        def opening(path):
            # The full source, audio and reveal schedule have already passed
            # prepare(). Verify this GOP on the publisher while encoding the rest.
            head = (scene, dict(summary), selection, track, size, audio, aac, path)
            events.put((sid, "opening", head))

        early = sid == ids[0] and on_segment is not None and summary["frame_count"] >= 2 * GOP
        encode_stream_frames(
            clip,
            sequence,
            FPS,
            GOP,
            threads,
            6_000_000,
            "superfast",
            on_opening=opening if early else None,
            opening_gops=min(3, summary["frame_count"] // GOP - 1) if early else 1,
        )
        summary["encoded_checks"] = verify_encoded_scene_fast(
            clip,
            {
                "size": [WIDTH, HEIGHT],
                "fps": FPS,
                "frame_count": summary["frame_count"],
                "scenes": [{"id": sid}],
            },
        )
        summary["encode_seconds"] = round(time.perf_counter() - begin, 3)
        if live:
            slots.mark(sid, "encoded")
        return scene, summary, selection, track, size, audio, aac, clip

    def accept(value, *, opening=False):
        nonlocal delivered
        index = len(reports)
        current = ids[index]
        scene, summary, selection, track, size, audio, aac, clip = value
        start = len(pcm) // 2
        scene = dict(scene, start_sample=start, end_sample=start + len(audio) // 2)
        summary["start_frame"] = frame(start)
        # The first segment owns the complete scene map. Subsequent segments
        # use that same cut and the same already-registered AAC packets.
        first_part = index != 0 or delivered == 0
        if first_part:
            stream.register_scene_audio(
                index,
                assets / current / "narration.wav",
                {
                    "id": current,
                    "frame_count": summary["frame_count"],
                    "start_sample": start,
                    "wav_sha256": scene["sha256"]["narration.wav"],
                    "aac_sha256": digest(aac.read_bytes()),
                },
                prepared=aac,
            )
        stream.approve(index, clip, opening=opening)
        if first_part and on_scene:
            cue_map = scene_map(scene, track, summary, size, settings)
            cue_map["endMs"] = scene["end_sample"] * 1000 // SAMPLE_RATE
            on_scene(summary["start_frame"], cue_map, segment=delivered)
        if on_segment:
            delivered += stream.publish_ready(on_segment)
        if not opening:
            pcm.extend(audio)
            reports.append(summary)
            selections[current] = selection

    # Future callbacks enqueue only, so provider threads never handle rendering
    # or wait for uploads. Keep finished clips on disk until their turn.
    for sid, slot in slots.items():
        slot.add_done_callback(lambda f, name=sid: events.put((name, "art_ready", f)))
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="clip") as pool:
        waiting = {}
        launched = set()
        active = 0
        while len(reports) < len(ids):
            sid, stage, event = events.get()
            if stage == "progress":
                if event.stage == "pressure":
                    progress["provider_pressure"] = True
                elif event.stage == "encoded":
                    progress["forecast"].verified(stages[sid], event.at)
                else:
                    progress["forecast"].note(stages[sid], event)
                    admit()
                continue
            if stage == "opening":
                accept(event, opening=True)
                if delivered == len(verified) + 1:
                    verified.append(time.monotonic())
                    admit()
                continue
            now = time.monotonic()
            since = event if stage == "encoding" else now
            if live:
                progress["forecast"].note(stages[sid], Milestone(stage, since))
            else:
                stages[sid].update(stage=stage, since=since)
            if stage == "encoding":
                admit()
                continue
            try:
                value = event.result()
            except CancelledError:
                raise RunError("Generation ended before every scene was approved.") from None
            if stage == "art_ready":
                stages[sid].setdefault("audio_ready", now)
                stages[sid]["duration"] = value["duration_samples"] / SAMPLE_RATE
                waiting[sid] = value
            else:
                active -= 1
                ready[sid] = value
            # Keep the queue here so a late opening can overtake later boards
            # waiting for CPU, without interrupting either active encode.
            while waiting and active < 2:
                chosen = _next_clip(
                    waiting,
                    launched,
                    opening_complete=bool(reports or ids[0] in ready),
                    active=active,
                )
                if chosen is None:
                    break
                pending = pool.submit(clip_for, chosen, waiting.pop(chosen))
                launched.add(chosen)
                active += 1
                pending.add_done_callback(lambda f, name=chosen: events.put((name, "verifying", f)))
            while len(reports) < len(ids) and ids[len(reports)] in ready:
                accept(ready.pop(ids[len(reports)]))
            admit()
    out = work / "lesson.mp4"
    receipt = stream.finish(out)
    count = frame(len(pcm) // 2)
    verification = verify_export_stream_copy(
        out, {"frame_count": count, "duration": count / FPS, "fps": FPS}, receipt, work
    )
    return reports, selections, len(pcm) // 2, digest(speech.write_wav(bytes(pcm))), verification
