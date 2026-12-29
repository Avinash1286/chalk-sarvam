"""Optional same-host wakeup hint. Convex still owns all queue state."""

from pathlib import Path
from threading import Event


def notify_workers(env):
    if name := env.get("CHALK_WAKE_FILE"):
        try:
            Path(name).touch(mode=0o600)
        except OSError:
            # A failed hint must never turn a successful enqueue into an error.
            pass


class IdlePoll:
    """Back off empty claims, checking a shared timestamp independently per queue."""

    def __init__(self, env, interval, stop=None, *, max_idle=30):
        self.stop = stop or Event()
        self.interval = interval
        self.max_ticks = max_idle * 10
        self.ticks = 1
        name = env.get("CHALK_WAKE_FILE")
        self.marker = Path(name) if name else None
        # Sample before claiming so an enqueue during the request is still noticed.
        self.last = self._stamp()

    def _stamp(self):
        if self.marker is not None:
            try:
                return self.marker.stat().st_mtime_ns
            except OSError:
                return None

    def wait(self):
        for _ in range(self.ticks):
            stamp = self._stamp()
            if stamp is None:
                self.ticks = 1
                self.stop.wait(self.interval)
                return
            if stamp != self.last:
                self.last = stamp
                self.ticks = 1
                return
            if self.stop.wait(0.1):
                return
        # Periodic claims also catch scheduled work and missed notifications.
        self.ticks = min(2 * self.ticks, self.max_ticks)
