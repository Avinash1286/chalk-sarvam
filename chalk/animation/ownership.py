"""Stage full-canvas artwork and measure v15 cue ownership in the media worker."""

from pathlib import Path
from shutil import copyfile

from ..storyboard.core import PlanError
from . import pixel_cache
from .mapping import map_board


def _stage(png: Path, root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    image = (root / "scene-1.png").absolute()
    if image.is_symlink():
        raise PlanError("Cannot stage an image through a symbolic link")
    if png.resolve() != image.resolve():
        copyfile(png, image)
    return image.resolve()


def inspect_board(
    board: dict,
    png: Path,
    root: Path,
    *,
    annotation: dict | None = None,
    revision: int = 0,
    artwork_feedback: dict | None = None,
) -> dict:
    """Return accepted geometry or the exact evidence needed by the private worker.

    No provider is called here. A corrected painting gets its own measurement
    of the restored features. Source measurements never transfer between boards.
    """
    if revision not in (0, 1):
        raise PlanError("A board has at most one correction")
    with pixel_cache.analysis_scope():
        return map_board(
            board,
            _stage(png, root),
            root.resolve(),
            annotation,
            exhausted=revision == 1 and annotation is not None,
            artwork_feedback=artwork_feedback,
        )


def assign(
    board: dict,
    png: Path,
    root: Path,
    *,
    annotation: dict | None = None,
    artwork_feedback: dict | None = None,
    selector_attempted: bool = False,
) -> tuple[Path, list[dict], dict]:
    """Freeze the disjoint masks for encode without requesting any additional review."""
    with pixel_cache.analysis_scope():
        image = _stage(png, root)
        result = map_board(
            board,
            image,
            root.resolve(),
            annotation,
            exhausted=selector_attempted or annotation is not None or artwork_feedback is not None,
            artwork_feedback=artwork_feedback,
        )
        if result["outcome"] != "ok":
            # A selector was unavailable or its response was unusable. Keep
            # the source and use measured native components on their real cues.
            result = map_board(board, image, root.resolve(), None, exhausted=True)
        return result["png"], result["regions"], result["ownership"]
