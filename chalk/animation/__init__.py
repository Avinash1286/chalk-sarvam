"""Speech-timed whiteboard animation on immutable source pixels."""

from .image_scene import ImageSceneError, ImageSceneRenderer, precompute_traces, source_content
from .pixel_cache import analysis_scope

__all__ = [
    "ImageSceneError",
    "ImageSceneRenderer",
    "analysis_scope",
    "precompute_traces",
    "source_content",
]
