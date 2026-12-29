"""Content-addressed, read-only pixel analysis for a single worker task."""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, UnidentifiedImageError

from ..storyboard.core import PlanError

_LIMIT = 128 * 1024 * 1024
_ENTRIES = 128


class _Cache:
    def __init__(self):
        self.entries = OrderedDict()
        self.bytes = 0
        self.ocr = {}


_current: ContextVar[_Cache | None] = ContextVar("pixel_analysis", default=None)


@contextmanager
def analysis_scope(previous=()):
    cache = _Cache()
    cache.entries.update(previous)
    cache.bytes = sum(size for _, size in cache.entries.values())
    token = _current.set(cache)
    try:
        yield
    finally:
        _current.reset(token)
        cache.entries.clear()
        cache.ocr.clear()


def reusable_pixels():
    """Transfer immutable, content-keyed pixels only. OCR decisions stay turn-local."""
    cache = _current.get()
    if cache is None:
        return ()
    return tuple(
        (key, entry)
        for key, entry in cache.entries.items()
        if key[0] in {"RGB", "ink", "components"} or key[:2] == ("native", "RGB")
    )


def ocr_cache():
    cache = _current.get()
    return cache.ocr if cache is not None else None


def _remember(key, build):
    cache = _current.get()
    if cache is None:
        return build()
    if key in cache.entries:
        cache.entries.move_to_end(key)
        return cache.entries[key][0]
    value = build()
    size = sum(item.nbytes for item in value[1:]) if isinstance(value, tuple) else value.nbytes
    if size <= _LIMIT:
        while cache.entries and (cache.bytes + size > _LIMIT or len(cache.entries) >= _ENTRIES):
            _, (_, evicted) = cache.entries.popitem(last=False)
            cache.bytes -= evicted
        cache.entries[key] = (value, size)
        cache.bytes += size
    return value


def _readonly(array):
    # Immutable backing bytes also prevent callers from re-enabling writes.
    return np.frombuffer(array.tobytes(), dtype=array.dtype).reshape(array.shape)


@dataclass(frozen=True, slots=True)
class _Image:
    sha256: str
    size: tuple[int, int]
    format: str | None
    frames: int
    opaque: bool
    _native: np.ndarray = field(repr=False, compare=False)

    @property
    def nbytes(self):
        return self._native.nbytes

    def _pixels(self, size, mode, resample):
        if self._native.ndim != (3 if mode == "RGB" else 2):
            raise ValueError("Unexpected pixel mode")
        if size is None or tuple(size) == self.size:
            return self._native
        return _remember(
            (mode, self.sha256, tuple(size)),
            lambda: np.asarray(Image.fromarray(self._native).resize(size, resample)),
        )

    def rgb(self, size=None):
        return self._pixels(size, "RGB", Image.Resampling.LANCZOS)

    def gray(self, size=None):
        return self._pixels(size, "L", Image.Resampling.NEAREST)

    def rgb_content(self, size=None):
        from .image_scene import source_content

        rgb = self.rgb(size)
        key = ("ink", self.sha256, self.size if size is None else tuple(size))
        return rgb, _remember(key, lambda: _readonly(source_content(rgb)))

    def content(self, size=None):
        return self.rgb_content(size)[1]


def _read(path, mode, expected_size=None):
    # A mask can be rewritten under the same name, size and timestamp. Hash
    # and decode the exact same snapshot so a repair never sees stale pixels.
    data = Path(path).read_bytes()
    digest = hashlib.sha256(data).hexdigest()

    def validate(image, frames):
        if expected_size is not None:
            if image.format != "PNG":
                raise UnidentifiedImageError("Expected a PNG source")
            if image.size != expected_size or frames != 1:
                raise PlanError("Wrong source size or animation")

    def decode():
        with Image.open(
            BytesIO(data), formats=["PNG"] if expected_size is not None else None
        ) as opened:
            frames = getattr(opened, "n_frames", 1)
            validate(opened, frames)
            opaque = (
                "A" not in opened.getbands()
                and "transparency" not in opened.info
                or opened.convert("RGBA").getextrema()[3] == (255, 255)
            )
            return _Image(
                digest, opened.size, opened.format, frames, opaque, np.asarray(opened.convert(mode))
            )

    result = _remember(("native", mode, digest), decode)
    validate(result, result.frames)
    return result


def board(path, *, expected_size=None):
    return _read(path, "RGB", expected_size)


def mask_image(path):
    return _read(path, "L")


def rgb(path, size=None):
    return board(path).rgb(size)


def mask(path, size=None):
    return mask_image(path).gray(size)


def content(path, size=None):
    return board(path).content(size)


def components(binary):
    pixels = np.ascontiguousarray(binary, dtype=np.uint8)

    def compute():
        count, *arrays = cv2.connectedComponentsWithStats(pixels, connectivity=8)
        return (count, *map(_readonly, arrays))

    if _current.get() is None:
        return compute()
    return _remember(("components", pixels.shape, hashlib.sha256(pixels).digest()), compute)
