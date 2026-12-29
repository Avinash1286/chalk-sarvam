from __future__ import annotations

import math

_STAGES = {
    "queued": (65, ("SceneDirection", "SceneDesign")),
    "designing": (55, ("SceneDirection", "SceneDesign")),
    "image_queue": (50, "image_queue"),
    "illustrating": (45, "image_generate"),
    "editing": (45, "image_edit"),
    # Mapping starts before the trace, timeline audit, encode and HLS packaging.
    "inspecting": (14, "local_inspect"),
    "remapping": (21, "selector_patch"),
    "art_ready": (11, "timeline_review"),
    "reviewing": (11, "timeline_review"),
    "preparing": (11, "timeline_review"),
    "encoding": (8, "scene_encode"),
    "verifying": (1, "scene_frame_qa"),
    "publishing": (1, "hls_publish"),
}

# Cold estimates include the remaining image work, possible corrections,
# local mapping, preparation and encoding. Use the older estimates only for
# snapshots without the live milestone feed.
_LIVE = {"inspecting": 37, "editing": 34, "illustrating": 48}
_REMOTE = {"designing", "image_queue", "illustrating", "editing", "inspecting", "remapping"}


def _valid_number(value: object) -> bool:
    return type(value) in (float, int) and math.isfinite(value)


def ready_for_playback(
    progress: dict, state: dict, count: int, prefix_seconds: float, now: float
) -> bool:
    """Admit a committed prefix only if the remaining scenes can meet their deadlines."""
    try:
        scenes = progress["scenes"]
        records = state["records"]
        if (
            not isinstance(scenes, list)
            or not isinstance(records, dict)
            or type(count) is not int
            or not 1 <= count <= len(scenes)
            or not _valid_number(prefix_seconds)
            or prefix_seconds <= 0
            or not _valid_number(now)
            or state["input"]["fps"] != 25
            or any(str(i) not in records for i in range(count))
            # The gateway projects each verified scene to True. The stream
            # writer retains a full record instead. Reject false markers even
            # beyond the prefix so they cannot bypass a missing scene.
            or any(
                record is not True and not isinstance(record, dict) for record in records.values()
            )
        ):
            return False
        if count == len(scenes):
            return True
        if (
            count == 1
            and prefix_seconds < 30
            and "1" not in records
            and scenes[1]["stage"] not in {"encoding", "verifying", "publishing"}
            and not (
                "forecast" in progress
                and scenes[1]["stage"] == "preparing"
                and "audio_ready" in scenes[1]
                and _valid_number(scenes[0].get("render_seconds"))
                and 0 < scenes[0]["render_seconds"]
            )
        ):
            return False
        budgets = {stage: seconds for stage, (seconds, _) in _STAGES.items()}
        if "forecast" in progress:
            budgets.update(_LIVE)
        budgets.update(progress.get("budget", {}))
        if (
            not _valid_number(progress["started"])
            or not _valid_number(progress["target_seconds"])
            or progress["target_seconds"] <= 0
            or any(not _valid_number(b) or b <= 0 for b in budgets.values())
        ):
            return False
        for i, item in enumerate(scenes):
            if item["id"] != f"s{i + 1:02}":
                return False
            if str(i) not in records and (
                item["stage"] not in _STAGES or not _valid_number(item["since"])
            ):
                return False
            if "audio_ready" in item and (
                not _valid_number(item["audio_ready"]) or "duration" not in item
            ):
                return False
            if "duration" in item and (
                not _valid_number(item["duration"]) or item["duration"] <= 0
            ):
                return False
            audio = state.get("audio", {}).get(str(i))
            if audio is not None and (
                type(audio["frame_count"]) is not int or audio["frame_count"] <= 0
            ):
                return False
        return _forecast({**progress, "budget": budgets}, state, count, prefix_seconds, now)
    except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError):
        return False


def _forecast(progress: dict, state: dict, count: int, prefix_seconds: float, now: float) -> bool:
    """Compare the estimated remaining supply time against each scene's media deadline."""
    scenes = progress["scenes"]
    lead = prefix_seconds
    default_duration = 0.75 * progress["target_seconds"] / len(scenes)
    fps = state["input"]["fps"]
    audio_ready = sorted((s for s in scenes if "audio_ready" in s), key=lambda s: s["audio_ready"])
    # Estimate the ordered narration backlog using this job's observed pace.
    # Exclude setup when two or more completed recordings give us a steady rate.
    audio_wait = 0.0
    pace = 1.0
    if audio_ready:
        first, last = audio_ready[0], audio_ready[-1]
        if len(audio_ready) > 1:
            denom = sum(s["duration"] for s in audio_ready[1:])
            pace = (last["audio_ready"] - first["audio_ready"]) / denom if denom > 0 else 1.0
        else:
            pace = (last["audio_ready"] - progress["started"]) / max(0.1, last["duration"])
        pace = max(0.1, pace) * 1.15
        # A long gap may be a blocked voice request. Only one recording
        # can earn credit from the elapsed time since the last completion.
        audio_wait -= min(default_duration * pace, max(0, now - last["audio_ready"]))
    for index in range(count, len(scenes)):
        key = str(index)
        item = scenes[index]
        audio = state.get("audio", {}).get(key)
        if key in state["records"]:
            # A verified clip already contains its narration. A later missing
            # scene must not inherit that clip's estimated synthesis time.
            record = state["records"][key]
            if isinstance(record, dict) and "frame_count" in record:
                frames = record["frame_count"]
                if type(frames) is not int or frames <= 0:
                    return False
                lead += frames / fps
                continue
        else:
            if "audio_ready" not in item and not audio and "recorded" not in item:
                audio_wait += default_duration * pace
            if item["stage"] == "failed" or item.get("provider_wait"):
                return False
            budget = progress["budget"][item["stage"]]
            # An overdue provider still needs a meaningful reserve until its next
            # stage is confirmed. Time spent waiting in the queue earns no lead.
            stage = item["stage"]
            elapsed = (
                0
                if stage in {"queued", "image_queue", "art_ready"}
                else max(0, now - item["since"])
            )
            if progress.get("provider_pressure") and (
                stage in _REMOTE or stage == "queued" or "audio_ready" not in item
            ):
                # After a real backoff, do not stake the first two scene boundaries
                # on another remote request. Local checks can still overlap playback.
                return False
            if stage in {"designing", "illustrating", "editing"} and elapsed > max(90, budget * 2):
                # Legacy CLI builds may wait several minutes without a retry event.
                return False
            remaining = max(0.25 * budget, budget - elapsed)
            if stage in {"queued", "designing", "image_queue"}:
                # A late design still has a whole image call ahead of it.
                remaining = max(remaining, progress["budget"].get("illustrating", 0))
            elif stage in {"illustrating", "editing"}:
                # A long-running remote call hasn't even begun local rendering.
                # Reserve its downstream time and a short provider tail. With two
                # scenes buffered this usually fits; with one, wait for real progress.
                # Edits have already spent the original inspection and
                # cannot buy a second edit. Only the last mapping remains.
                downstream = progress["budget"]["remapping" if stage == "editing" else "inspecting"]
                remaining = max(remaining, downstream + min(8.0, budget * 0.2))
            elif stage in {"inspecting", "remapping"}:
                # A stalled selector still has the full local audit ahead.
                remaining = max(remaining, progress["budget"]["reviewing"])
            if "forecast" in progress:
                # An overdue remote operation is evidence of uncertainty,
                # never evidence that a request is nearly complete.
                if stage in _REMOTE and now - item["since"] > budget:
                    return False
                if stage == "encoding" and elapsed > 2 * budget:
                    return False  # Wait for verification on a saturated worker.
                if stage == "preparing":
                    # An encoder has actually started work on the committed
                    # board. Reserve at least twice the first clip's measured
                    # time, scaling up for a longer soundtrack. A queued clip
                    # cannot qualify, nor can one already taking too long.
                    if elapsed > budget:
                        return False
                    if index == 1 and "render_seconds" in scenes[0]:
                        scale = max(1, item["duration"] / scenes[0]["duration"])
                        remaining = max(budget, 2 * scenes[0]["render_seconds"] * scale)
                if "recorded" in item and not audio and "audio_ready" not in item:
                    # Once alignment has taken triple its ordinary allowance,
                    # no longer rely on that allowance for a missing soundtrack.
                    if not _valid_number(item["recorded"]) or now - item["recorded"] > 15:
                        return False
                if stage == "inspecting":
                    remaining = max(remaining, 24)  # a possible image edit + reinspection
                remaining = progress["forecast"].estimate(item, elapsed, remaining)
            if not audio and "audio_ready" not in item:
                remaining = max(
                    remaining,
                    (5.0 if "recorded" in item else max(0, audio_wait))
                    + progress["budget"].get("reviewing", 20),
                )
            if remaining + 4 > lead:
                return False
        lead += audio["frame_count"] / fps if audio else item.get("duration", default_duration)
    return True
