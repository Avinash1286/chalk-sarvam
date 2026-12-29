"""Private, deterministic transfer of one lesson's immutable render inputs."""

import json
import stat
import struct
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, BadZipFile, ZipFile, ZipInfo

from .assets import V15_ARTIFACTS, scene_artifacts
from .render import _inputs
from .run import RunError

MAX_BYTES = 256 * 1024 * 1024
_MAX_SCENES = 14
_MANIFEST = "assets/manifest.json"
_REVIEW = "review.json"
_INVALID = (OSError, ValueError, KeyError, TypeError, IndexError, RecursionError, struct.error)


def _names(manifest: bytes, reviewed: bool) -> list[str]:
    doc = json.loads(manifest)
    scenes = doc["scenes"]
    if not isinstance(scenes, list) or not 1 <= len(scenes) <= _MAX_SCENES:
        raise RunError("Expected a completed lesson with at most 14 scenes.")
    # Never derive a filesystem path from uploaded identifiers.
    names = [_MANIFEST, "assets/lesson.wav"]
    for i, scene in enumerate(scenes, 1):
        files = scene_artifacts(scene)
        if (files == V15_ARTIFACTS) != (doc.get("settings", {}).get("pipeline") == "v15"):
            raise RunError("Scene files and lesson settings do not agree.")
        names.extend(f"assets/s{i:02}/{name}" for name in files)
    if reviewed:
        names.append(_REVIEW)
    return names


def _source(run: Path, name: str) -> Path:
    path = run
    for part in Path("assignment.json" if name == _REVIEW else name).parts:
        path /= part
        if path.is_symlink() or path.is_junction():
            raise RunError("Linked lesson inputs cannot be exported.")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES:
        raise RunError("Expected a regular, bounded lesson input.")
    return path


def _check(run: Path, review: Path | None) -> None:
    lesson = _inputs(run / "assets")
    if review:
        data = json.loads(review.read_bytes())
        if (
            not isinstance(data, dict)
            or data.keys() != {s["id"] for s in lesson["scenes"]}
            or any(
                not isinstance(row, dict)
                or not isinstance(row.get("signature"), str)
                or not isinstance(row.get("assignment"), dict)
                or not isinstance(row.get("anchors", {}), dict)
                or row.keys() - {"signature", "assignment", "anchors"}
                for row in data.values()
            )
        ):
            raise RunError("Expected one drawing assignment per scene.")


def pack(run: Path, *, reviewed: bool = False) -> bytes:
    """Export only Stage 2 inputs and, on request, the last rendered assignment."""
    try:
        if run.is_symlink() or run.is_junction():
            raise RunError("Expected a private lesson directory.")
        names = _names(_source(run, _MANIFEST).read_bytes(), reviewed)
        files = {name: _source(run, name) for name in names}
        if sum(path.stat().st_size for path in files.values()) > MAX_BYTES:
            raise RunError("Lesson inputs exceed the transfer limit.")
        _check(run, files.get(_REVIEW))
        raw = BytesIO()
        with ZipFile(raw, "w", allowZip64=False) as archive:
            for name, path in files.items():
                entry = ZipInfo(name)  # Fixed timestamp, independent of the host.
                entry.create_system = 3
                entry.external_attr = (stat.S_IFREG | 0o600) << 16
                archive.writestr(entry, path.read_bytes())
        if raw.tell() > MAX_BYTES:
            raise RunError("Lesson archive exceeds the transfer limit.")
        return raw.getvalue()
    except _INVALID:
        raise RunError("Supply a complete, readable lesson for export.") from None


def _check_directory(raw: bytes) -> None:
    # Bound the directory *before* ZipFile allocates an object per member. The
    # writer needs neither ZIP64, multiple disks, comments nor extra fields.
    if not 22 <= len(raw) <= MAX_BYTES:
        raise RunError("Invalid lesson archive size.")
    magic, disk, start, entries, total, size, offset, comment = struct.unpack_from(
        "<4s4H2IH", raw, -22
    )
    if (
        magic != b"PK\x05\x06"
        or disk
        or start
        or comment
        or entries != total
        or total > 3 + _MAX_SCENES * len(V15_ARTIFACTS)
        or size > 128 * total
        or offset + size != len(raw) - 22
        or raw[-42:-38] == b"PK\x06\x07"
    ):
        raise RunError("Invalid lesson archive directory.")


def unpack(raw: bytes, run: Path) -> Path | None:
    """Publish verified inputs into a fresh worker directory without merging files."""
    if run.exists() or run.is_symlink() or run.is_junction():
        raise RunError("Use a fresh lesson directory.")
    try:
        _check_directory(raw)
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            members = set(archive.namelist())
            if (
                len(members) != len(entries)
                or sum(info.file_size for info in entries) > MAX_BYTES
                or any(
                    info.orig_filename != info.filename
                    or info.flag_bits
                    or info.compress_type != ZIP_STORED
                    or info.file_size != info.compress_size
                    or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)
                    for info in entries
                )
            ):
                raise RunError("Invalid lesson archive entries.")
            reviewed = _REVIEW in members
            names = _names(archive.read(_MANIFEST), reviewed)
            if set(names) != members:
                raise RunError("Unexpected or missing lesson files.")
            run.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with TemporaryDirectory(dir=run.parent) as temp:
                stage = Path(temp)
                for name in names:
                    path = stage / name
                    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    path.write_bytes(archive.read(name))
                _check(stage, stage / _REVIEW if reviewed else None)
                stage.rename(run)
        return run / _REVIEW if reviewed else None
    except (*_INVALID, BadZipFile, NotImplementedError, EOFError):
        raise RunError("Cannot read the private lesson archive.") from None
