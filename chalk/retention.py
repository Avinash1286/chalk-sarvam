"""Expire settled generation payloads on an idle worker. Preview unless --apply."""

import argparse
import hashlib
import json
import re
import stat
import time
from contextlib import ExitStack
from pathlib import Path

from .assets import _exclusive
from .control import Control, ControlError, settings
from .models import MODELS
from .run import RunError

_JOB = re.compile(r"generated-([a-z0-9]{32})")
_LOCKS = (".assets.lock", ".video.lock")
# Only files produced by the worker, never operator exports, reviews or arbitrary trees.
_OPERATION = re.compile(
    r"plan-correction|assets/(?:script(?:-correction)?|review|correct-script|s[0-9]{2}/(?:direction|correction|image(?:-original|-edit)?|"
    r"direction-correction|design(?:-correction)?|select(?:-correction)?|upload|"
    r"(?:bulbul|saaras)/chunk-[0-9]{2}))|vision/s[0-9]{2}"
)
_PAYLOAD = re.compile(
    r"(?:brief|directors|plan|render|assignment)\.json|lesson\.mp4|"
    r"assets/(?:(?:settings|lesson-script|speech-rate|manifest|review|repairs)\.json|lesson\.wav)|"
    r"assets/s[0-9]{2}/(?:(?:director|prompt|observations|timing|manifest|direction|design|board|board_prompt|spoken|selectors|edit_prompt|artwork_feedback)\.json|narration\.wav)|"
    r"render-cache/(?:maps/image-scene-[a-f0-9]{64}\.npz|traces/[a-f0-9]{64}\.trace)"
)
_WIRE = {"request.json", "response.bin", "usage.json", "input.wav"}
_IMAGE = {"request.json", "accepted.json", "status.json", "board.png"}


def _directory(path: Path):
    if path.is_symlink() or path.is_junction() or not path.is_dir() or path.is_mount():
        raise RunError("Unsafe worker directory.")


def _settled(folder: Path, *, plan=False):
    receipt = folder / "receipt.json"
    if receipt.stat().st_size > 4096:
        raise RunError("Oversized receipt.")
    row = json.loads(receipt.read_bytes())
    if (
        not isinstance(row, dict)
        or row.get("status") != "complete"
        or "pending_reply" in row
        or (plan and row.get("model") not in MODELS)
        or (
            folder.name in ("image", "image-original", "image-edit")
            and not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", row.get("prediction_id") or "")
        )
    ):
        raise RunError("Unsettled receipt.")
    bindings = {"request.json": "request_sha256", "response.bin": "response_sha256"}
    if folder.name in ("image", "image-original", "image-edit"):
        bindings = {
            "request.json": "request_sha256",
            "accepted.json": "response_sha256",
            "board.png": "board_sha256",
        }
    if folder.parent.name == "saaras":
        bindings["input.wav"] = "audio_sha256"
    for name, field in bindings.items():
        expected = row.get(field)
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise RunError("Invalid receipt.")
        # An interrupted cleanup can leave only some of the payloads behind.
        path = folder / name
        if path.exists():
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                    raise RunError("Payload mismatch.")


def _payloads(run: Path, cutoff: float) -> dict[Path, int]:
    """Inspect before touching any payload. Never descend through a link."""
    pending = [run]
    payloads = {}
    while pending:
        folder = pending.pop()
        _directory(folder)
        prefix = folder.relative_to(run).as_posix()
        operation = folder == run or _OPERATION.fullmatch(prefix)
        if folder.name == "image" and (folder.parent / "image-original").exists():
            operation = False
        for path in folder.iterdir():
            info = path.lstat()
            if path.is_junction() or stat.S_ISLNK(info.st_mode):
                raise RunError("Linked worker content.")
            if stat.S_ISDIR(info.st_mode):
                if len(path.relative_to(run).parts) > 4:
                    raise RunError("Unexpected directory.")
                pending.append(path)
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise RunError("Unexpected file.")
            if folder == run and path.name in _LOCKS:
                continue
            if info.st_mtime > cutoff:
                raise RunError("Recent local activity.")
            if operation and path.name == "receipt.json":
                continue
            if not (
                _PAYLOAD.fullmatch(path.relative_to(run).as_posix())
                or (
                    not operation
                    and folder.name == "image"
                    and path.name == "board.png"
                    and (folder.parent / "image-original" / "receipt.json").is_file()
                )
                or operation
                and path.name
                in (_IMAGE if folder.name in ("image", "image-original", "image-edit") else _WIRE)
            ):
                raise RunError("Unexpected payload.")
            payloads[path] = info.st_size
        if operation:
            _settled(folder, plan=folder == run or prefix == "plan-correction")
    return payloads


def sweep(service, *, days: int = 7, apply: bool = False, job: str | None = None):
    if days < 1 or job is not None and not _JOB.fullmatch(f"generated-{job}"):
        raise ValueError("Expected a valid retention period and job ID.")
    root = Path("runs")
    cutoff = time.time() - 86400 * days
    counts = dict(preview=not apply, eligible=0, bytes=0, retained=0, protected=0)
    if not root.exists():
        return counts
    _directory(root)
    for run in root.iterdir():
        match = _JOB.fullmatch(run.name)
        if not match or job is not None and match[1] != job:
            continue
        try:
            _directory(run)
            if run.stat().st_mtime > cutoff:
                counts["retained"] += 1
                continue
            payloads = _payloads(run, cutoff)
            if not payloads:
                continue
            row = service.call("retention", id=match[1])
            if not (
                isinstance(row, dict)
                and row.get("id") == match[1]
                and row.get("status") in ("complete", "cancelled")
                and type(row.get("updatedAt")) is int
                and 0 < row["updatedAt"] <= cutoff * 1000
            ):
                counts["retained"] += 1
                continue
            with ExitStack() as stack:
                for name in _LOCKS:
                    if apply or (run / name).exists():
                        stack.enter_context(_exclusive(run, name))
                if apply:
                    if _payloads(run, cutoff) != payloads:
                        raise RunError("Local payloads changed.")
                    # Keep every operation's receipt and directory as a permanent claim.
                    # Removing the brief first also disables the assets command after a crash.
                    for path in sorted(payloads, key=lambda p: p != run / "brief.json"):
                        path.unlink()
                counts["eligible"] += 1
                counts["bytes"] += sum(payloads.values())
        except (RunError, OSError, ValueError, TypeError, RecursionError):
            counts["protected"] += 1
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=7, help="Minimum age in days (default 7).")
    parser.add_argument("--job", help="Limit to one 32-character generation job ID.")
    parser.add_argument(
        "--apply", action="store_true", help="Permanently remove eligible payloads."
    )
    args = parser.parse_args()
    try:
        service = Control(settings(), "worker")
        try:
            result = sweep(service, days=args.days, apply=args.apply, job=args.job)
        finally:
            service.close()
    except (ControlError, KeyError, RunError, OSError, ValueError):
        parser.error("Check worker configuration, directory, retention period and job ID.")
    print(json.dumps(result))
    return 1 if result["protected"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
