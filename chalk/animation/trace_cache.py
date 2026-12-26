"""Optional, job-private cache of normalized Animator stroke progress.

Each file contains a SHA-256 over the input key and the exact float32 values,
then one value per owned pixel in row-major order. The authoritative source
and ownership masks supply the length and coordinates. No dimensions, paths,
pixel colors, or timestamps are deserialized from the cache.
"""

from __future__ import annotations

import os
import re
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

_MAX_BYTES = 256 * 1024 * 1024
_JOB = re.compile(r"[0-9a-f]{64}")
_ENTRY = re.compile(r"[0-9a-f]{64}\.trace")
_DIGEST_SIZE = sha256().digest_size
_FLOAT = np.dtype("<f4")


def _linked(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _digest(key: bytes, values: np.ndarray) -> bytes:
    check = sha256(key)
    check.update(values)
    return check.digest()


class TraceCache:
    """One job directory. Concurrent workers may independently replace each entry."""

    def __init__(self, directory: str | Path):
        self.directory = Path(directory)
        self.scope = sha256(os.fsencode(self.directory.name)).digest()
        self.wrote = False

    def read(self, key: bytes, count: int) -> np.ndarray | None:
        path = self.directory / (key.hex() + ".trace")
        expected = _DIGEST_SIZE + count * _FLOAT.itemsize
        try:
            if (
                _linked(self.directory.parent)
                or _linked(self.directory)
                or _linked(path)
                or not path.is_file()
                or path.stat().st_size != expected
            ):
                return None
            with path.open("rb") as handle:
                digest = handle.read(_DIGEST_SIZE)
                values = np.frombuffer(handle.read(count * _FLOAT.itemsize), dtype=_FLOAT)
                if (
                    values.size != count
                    or handle.read(1)
                    or digest != _digest(self.scope + key, values)
                ):
                    return None
            if not (np.isfinite(values).all() and values.min() >= 0 and values.max() <= 1):
                return None
            return values.astype(np.float32, copy=False)
        except (OSError, ValueError):
            # A partial write, eviction or bad entry costs one region retrace.
            return None

    def write(self, key: bytes, progress: np.ndarray) -> None:
        try:
            if _linked(self.directory.parent) or _linked(self.directory):
                return
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            values = np.ascontiguousarray(progress, dtype=_FLOAT)
            path = self.directory / (key.hex() + ".trace")
            temporary = NamedTemporaryFile(dir=self.directory, delete=False)
            try:
                with temporary:
                    temporary.write(_digest(self.scope + key, values))
                    temporary.write(values)
                os.replace(temporary.name, path)
                self.wrote = True
            finally:
                Path(temporary.name).unlink(missing_ok=True)
        except OSError:
            # Full, read-only or concurrently evicted storage must not fail encode.
            pass

    def trim(self) -> None:
        """Bound traces across job directories, oldest writes first."""
        if not self.wrote:
            return
        root = self.directory.parent
        try:
            if _linked(root):
                return
            jobs = [self.directory]
            if root.name == "traces" and _JOB.fullmatch(self.directory.name):
                jobs = [p for p in root.iterdir() if _JOB.fullmatch(p.name)]
            entries = []
            total = 0
            for job in jobs:
                if _linked(job) or not job.is_dir():
                    continue
                for entry in job.iterdir():
                    if _ENTRY.fullmatch(entry.name) and not _linked(entry) and entry.is_file():
                        try:
                            meta = entry.stat()
                        except OSError:
                            continue
                        entries.append((meta.st_mtime_ns, meta.st_size, entry))
                        total += meta.st_size
            if total <= _MAX_BYTES:
                return
            for _, size, entry in sorted(entries):
                try:
                    entry.unlink(missing_ok=True)
                    total -= size
                except OSError:
                    continue
                if total <= _MAX_BYTES:
                    break
        except OSError:
            pass
