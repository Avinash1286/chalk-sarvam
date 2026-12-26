"""Schedule instant lettering and ordered graphic traces against one PCM clock."""

from collections import defaultdict

import numpy as np

from .encode import FPS, SAMPLE_RATE
from .regions import Board
from .run import RunError


def frame(sample: int) -> int:
    """First frame whose presentation timestamp is at or after a sample."""
    return (sample * FPS + SAMPLE_RATE - 1) // SAMPLE_RATE


def _nearby(text, graphics):
    left, t, r, b = text["box"]

    def distance(g):
        x, y, u, v = g["box"]
        dx, dy = max(x - r, left - u, 0), max(y - b, t - v, 0)
        centers = np.hypot(x + u - left - r, y + v - t - b) * 0.5
        return np.hypot(dx, dy) + 0.35 * centers - 50 * int(dx == 0 or dy == 0)

    return min(graphics, key=distance)["id"]


def _at_word(track, cue, word):
    if not word:
        return cue["start_sample"]
    for w in track["words"]:
        if (
            cue["start_sample"] <= w["start_sample"] < cue["end_sample"]
            and w["text"].casefold().strip(".,?!:;") == word.casefold()
        ):
            return w["start_sample"]
    raise RunError("A reviewed word must belong to its spoken phrase.")


def schedule(board: Board, track: dict, start: int, assignment: dict, anchors: dict):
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
                when = cues[assignment[_nearby(p, graphics)]]["start_sample"]
            rid = p["id"]
            begin = local(when)
            events.append(dict(region_id=rid, action="show", start_frame=begin, end_frame=begin))
            members[rid] = [rid]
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
