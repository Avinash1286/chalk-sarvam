"""Schedule instant lettering and ordered graphic traces against one PCM clock."""

from collections import defaultdict

from .encode import FPS, HEIGHT, SAMPLE_RATE, WIDTH
from .grounding import nearby
from .languages import DEFAULT_LANGUAGE, LANGUAGES
from .regions import Board
from .run import RunError


def frame(sample: int) -> int:
    """First frame whose presentation timestamp is at or after a sample."""
    return (sample * FPS + SAMPLE_RATE - 1) // SAMPLE_RATE


def _at_word(track, cue, word):
    if not word:
        return cue["start_sample"]
    punctuation = ".,?!:;।॥"
    target = word.casefold().strip(punctuation)
    for w in track["words"]:
        if (
            cue["start_sample"] <= w["start_sample"] < cue["end_sample"]
            and w["text"].casefold().strip(punctuation) == target
        ):
            return w["start_sample"]
    raise RunError("A reviewed word must belong to its spoken phrase.")


def schedule(
    board: Board,
    track: dict,
    start: int,
    assignment: dict,
    anchors: dict,
    *,
    director: dict | None = None,
):
    """Quantize absolute boundaries once. The final frame persists through the cut."""
    origin = frame(start)
    count = frame(start + track["duration_samples"]) - origin
    cues = {c["beat_id"]: c for c in track["cues"]}
    graphics = [p for p in board.parts if p["kind"] == "graphic"]
    if not graphics or count < 2 or set(anchors) - set(assignment):
        raise RunError("Missing drawing, invalid word anchor or scene too short.")
    groups = defaultdict(list)
    for p in graphics:
        pid = p["id"]
        cue = cues[assignment[pid]]
        onset = _at_word(track, cue, anchors.get(pid))
        groups[(onset, cue["beat_id"])].append(pid)

    def local(sample):
        return min(count - 1, frame(start + sample) - origin)

    events = []
    members = {}
    for p in board.parts:
        if p["kind"] == "text":
            when = p["start_sample"]
            if when is None:
                when = cues[assignment[nearby(p, graphics)]]["start_sample"]
            rid = p["id"]
            begin = local(when)
            events.append(dict(region_id=rid, action="show", start_frame=begin, end_frame=begin))
            members[rid] = [rid]
    continuous = director is not None and director.get("reveal_version", 1) >= 2
    layout = any(p.get("text_source") == "layout" for p in board.parts)
    area = board.pixels.shape[0] * board.pixels.shape[1]
    ordered = sorted(groups)
    for i, (onset, beat) in enumerate(ordered):
        begin = min(local(onset), count - 2)
        phrase_end = local(cues[beat]["end_sample"])
        next_start = local(ordered[i + 1][0]) if i + 1 < len(ordered) else count
        # Reserve a short reading interval. Extend a single large drawing through
        # the explanation but never let it obscure a later cue or cross the cut.
        window = max(1, min(next_start - 2, phrase_end, count - 1) - begin)
        ids = groups[onset, beat]
        parts = [p for p in graphics if p["id"] in ids]
        extent = max(max(p["box"][2] - p["box"][0], p["box"][3] - p["box"][1]) for p in parts)
        natural = min(window, round((2.2 if window <= 4 * FPS else 2.8) * FPS))
        active = max(
            natural, min(round(10 * FPS * extent / board.pixels.shape[1]), round(0.80 * window))
        )
        if len(parts) > 1:
            active = max(active, min(round(0.78 * window), round(1.9 * FPS * len(parts))))
        if continuous and next_start > phrase_end:
            # Several phrases can explain the same connected diagram. Give
            # its strokes room to finish, keeping the next actual onset fixed.
            # Bound the extra time by painted area so one tiny dot never
            # crawls across an otherwise empty interval.
            fraction = sum(p["pixels"] for p in parts) / area
            room = min(next_start - 2, count - 1) - begin
            if layout and fraction >= 0.0025:
                # Whole Indic lines appear in one frame. Let substantial ink
                # carry the explanation instead. Budget at least 60 painted
                # output pixels per additional frame on average, allowing
                # for pale strokes that are hard to see on white.
                # A small accent must still finish within its spoken phrase.
                budget = min(12 * FPS, round(WIDTH * HEIGHT * fraction / 60))
                if fraction < 0.009:
                    budget = min(budget, window)
                active = max(active, min(round(0.86 * room), budget))
            if fraction >= 0.009:
                left = min(p["box"][0] for p in parts)
                right = max(p["box"][2] for p in parts)
                span = max(extent, right - left) / board.pixels.shape[1]
                bodies = sum(p["pixels"] >= area * 0.015 for p in parts)
                # A compact group of distinct objects (cells, lenses, weights)
                # takes several strokes even when its bounding box is small.
                # Ignore specks and keep the exact onset of the next drawing.
                objects = sum(p["pixels"] >= area * 0.0025 for p in parts)
                work = 1.25 + 4 * span + 18 * fraction + 1.7 * (bodies > 1)
                budget = round(FPS * min(8, max(work, 0.9 * objects)))
                active = max(active, min(round(0.86 * room), budget))
        rid = f"draw{i + 1:03}"
        events.append(
            dict(
                region_id=rid,
                action="reveal",
                beat_id=beat,
                start_frame=begin,
                end_frame=begin + active,
            )
        )
        members[rid] = ids
    return count, events, members


def scene_map(scene: dict, track: dict, summary: dict, size: tuple[int, int], settings) -> dict:
    """Only the renderable board and aligned narration, on the lesson clock."""
    start = scene["start_sample"]

    def audio_ms(sample):
        return ((start + sample) * 1000 + SAMPLE_RATE - 1) // SAMPLE_RATE

    def frame_ms(local):
        return (summary["start_frame"] + local) * 1000 // FPS

    cues = []
    indexes = {}
    for cue in track["cues"]:
        words = [
            {"atMs": audio_ms(w["start_sample"]), "text": w["text"]}
            for w in track.get("words", [])
            if cue["start_sample"] <= w["start_sample"] < cue["end_sample"]
        ]
        indexes[cue["beat_id"]] = len(cues)
        cues.append(
            dict(
                startMs=audio_ms(cue["start_sample"]),
                endMs=audio_ms(cue["end_sample"]),
                words=words,
            )
        )

    events = {
        pid: event for event in summary["events"] for pid in summary["members"][event["region_id"]]
    }
    regions = []
    for part in summary["parts"]:
        event = events[part["id"]]
        # A single trace can draw several disconnected parts in sequence.
        # Wait for its end before offering any box as a complete object.
        # Lettering is instantaneous, so its start and end are identical.
        region = dict(
            id=f"{scene['id']}:{part['id']}",
            atMs=frame_ms(event["end_frame"]),
            kind=part["kind"],
            box=[round(p / axis, 6) for p, axis in zip(part["box"], size * 2, strict=True)],
        )
        if part["kind"] == "text":
            region.update(text=part["text"], title=part["title"])
        else:
            region["cue"] = indexes[event["beat_id"]]
        regions.append(region)
    language = settings.get("language") if isinstance(settings, dict) else None
    return dict(
        scene=int(scene["id"][1:]),
        language=language
        if isinstance(language, str) and language in LANGUAGES
        else DEFAULT_LANGUAGE,
        startMs=frame_ms(0),
        cues=cues,
        regions=regions,
    )
