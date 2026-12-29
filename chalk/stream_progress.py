"""Local, advisory milestones. A scene future still resolves only after durable approval."""

import math
import time
from collections import deque
from concurrent.futures import Future
from dataclasses import dataclass
from functools import lru_cache
from queue import Queue
from threading import Lock


@dataclass(frozen=True, slots=True)
class Milestone:
    stage: str
    at: float
    seconds: float | None = None


class SceneSlots(dict[str, Future[dict]]):
    """Share the publisher's wake-up queue, never a mutable progress dictionary."""

    def __init__(self, jobs, quality):
        super().__init__((job["scene_plan"]["id"], Future()) for job in jobs)
        self.profile = (jobs[0].get("model"), quality)
        self.events = Queue()

    def mark(self, sid, stage, seconds=None):
        self.events.put((sid, "progress", Milestone(stage, time.monotonic(), seconds)))


class _History:
    def __init__(self):
        self.times = deque(maxlen=64)
        self.lock = Lock()

    def record(self, elapsed):
        if math.isfinite(elapsed) and elapsed > 0:
            with self.lock:
                self.times.append(elapsed)

    def tail(self, age):
        # Only compare paths that were still in this part of the pipeline at
        # this age. A long provider call must not age into a false success.
        with self.lock:
            remaining = sorted(t - age for t in self.times if t > age)
        if len(remaining) < 12:
            return None
        return remaining[math.ceil(0.95 * len(remaining)) - 1]


@lru_cache(maxsize=256)
def _recent(profile, stage, duration_band):
    # Process-local aggregate only. No job, user, picture or prompt is retained.
    return _History()


class Forecast:
    """Learn time from each milestone through verified encoding, including rework."""

    def __init__(self, profile):
        self.profile = profile
        self.starts = {}

    @staticmethod
    def band(item):
        # A long narration changes tracing/encoding cost. Use the measured
        # duration as soon as available, never credit an unaligned soundtrack.
        return math.ceil(item["duration"] / 10)

    def note(self, item, milestone):
        stage = milestone.stage
        if stage == "aligned":
            item.update(audio_ready=milestone.at, duration=milestone.seconds)
            return
        if stage == "recorded":
            item["recorded"] = milestone.at
            return
        item.update(stage=stage, since=milestone.at)
        self.starts.setdefault(item["id"], {})[stage] = milestone.at

    def verified(self, item, now):
        for stage, start in self.starts.pop(item["id"], {}).items():
            _recent(self.profile, stage, self.band(item)).record(now - start)
            if stage == "preparing":
                item["render_seconds"] = now - start

    def estimate(self, item, age, fallback):
        if "duration" not in item:
            return fallback
        tail = _recent(self.profile, item["stage"], self.band(item)).tail(age)
        if tail is None:
            return fallback
        # Do not let a fast batch erase more than a quarter of the cold
        # estimate. A slow tail can extend the forecast without an upper cap.
        return max(0.75 * fallback, tail)
