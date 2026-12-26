"""Authenticated MP4 delivery with bounded, verified disk reuse and HTTP ranges."""

import hashlib
import os
from collections import OrderedDict
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from fastapi.responses import FileResponse

from .control import MAX_FILE, Control


class _Download(FileResponse):
    def __init__(self, path, release):
        super().__init__(
            path, media_type="video/mp4", filename="lesson.mp4", content_disposition_type="inline"
        )
        self.release = release

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.release()


class Movies:
    """Check authorization in Convex on every request, even on cache hits."""

    def __init__(self, control: Control):
        self.control = control
        self.temp = TemporaryDirectory(prefix="chalk-mp4-")
        self.lock = Lock()
        self.readers = OrderedDict()

    def _evict(self):
        total = sum(path.stat().st_size for path in self.readers)
        for path, count in list(self.readers.items()):
            if total <= MAX_FILE:
                break
            if count == 0:
                total -= path.stat().st_size
                path.unlink()
                del self.readers[path]

    def response(self, ref):
        name = hashlib.sha256(ref["sha256"].encode()).hexdigest()
        path = Path(self.temp.name) / name
        with self.lock:
            if path not in self.readers:
                partial = path.with_suffix(".tmp")
                try:
                    with partial.open("wb") as output:
                        for chunk in self.control.chunks(ref):
                            output.write(chunk)
                    os.replace(partial, path)
                finally:
                    partial.unlink(missing_ok=True)
                self.readers[path] = 0
            self.readers[path] += 1
            self.readers.move_to_end(path)
            self._evict()

        def release():
            with self.lock:
                self.readers[path] -= 1
                self._evict()

        return _Download(path, release)

    def close(self):
        self.temp.cleanup()
