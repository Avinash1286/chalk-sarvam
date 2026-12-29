"""One-shot, process-local handoff from temporary board inspection to the encoder."""

import json
from collections import OrderedDict
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from threading import Lock

from ..storyboard.core import json_hash
from . import pixel_cache
from .atomic_file import write_atomic
from .checks import _hash
from .mapping import REPORT, SIZE, TAG

# A miss merely recomputes the same measurements from durable scene inputs.
# Only retain compressed masks for verified boards. Pending selectors can
# reuse immutable decompositions, never recognition or acceptance decisions.
_MAX_BYTES = 48 * 1024 * 1024
_MAX_SCENES = 16
_lock = Lock()


@dataclass(frozen=True, slots=True)
class _Entry:
    size: int
    pixels: tuple = ()
    selector: str = ""
    evidence: bytes = b""
    files: tuple[tuple[Path, bytes], ...] = ()


_pending: OrderedDict[tuple, _Entry] = OrderedDict()


def take(scene, board, image):
    key = (scene.resolve(), json_hash(board), _hash(image), SIZE)
    with _lock:
        return key, _pending.pop(key, None)


def _offer(key, entry):
    if entry.size > _MAX_BYTES:
        return
    with _lock:
        _pending.pop(key, None)
        total = entry.size + sum(v.size for v in _pending.values())
        while _pending and (len(_pending) >= _MAX_SCENES or total > _MAX_BYTES):
            # Evict large intermediate arrays before verified mask bundles.
            oldest = next((k for k, v in _pending.items() if v.pixels), next(iter(_pending)))
            total -= _pending.pop(oldest).size
        _pending[key] = entry


def remember(key, result, annotation, feedback):
    if result["outcome"] == "needs_selector":
        pixels = pixel_cache.reusable_pixels()
        _offer(key, _Entry(sum(entry[1] for _, entry in pixels), pixels=pixels))
        return
    if result["outcome"] != "ok":
        return
    checks = result["ownership"]
    if (
        checks["method"] not in ("local", "selector")
        or not checks["all_source_ink_owned"]
        or checks["overlapping_ink"]
        or not checks["final_source_identity"]
        or (checks["board_sha256"], checks["source_sha256"]) != key[1:3]
    ):
        return
    root = result["png"].parent
    regions = []
    try:
        files = {Path(f"{TAG}-ownership.json"): None}
        if "repair_sha256" in checks:
            files[Path(REPORT)] = checks["repair_sha256"]
        for region in result["regions"]:
            item = dict(region)
            if item.get("mask"):
                relative = Path(item["mask"]).resolve().relative_to(root)
                files[relative] = checks["mask_hashes"][item["id"]]
                item["mask"] = relative.as_posix()
            regions.append(item)
        evidence = json.dumps([regions, checks], ensure_ascii=False).encode()
        blobs = []
        size = len(evidence)
        for relative, expected in files.items():
            data = (root / relative).read_bytes()
            size += len(data)
            if size > _MAX_BYTES or (expected and sha256(data).hexdigest() != expected):
                return
            blobs.append((relative, data))
    except (OSError, ValueError, TypeError):
        # A transient scratch file issue must not invalidate an accepted selector.
        return
    signature = json_hash([annotation, feedback])
    _offer(key, _Entry(size, selector=signature, evidence=evidence, files=tuple(blobs)))


def restore(entry, image, annotation, feedback, selector_attempted):
    if not entry or not entry.evidence or entry.selector != json_hash([annotation, feedback]):
        return None
    if selector_attempted and annotation is None:
        return None
    root = image.parent
    if any(path != image for path in root.iterdir()):
        return None  # Never replace existing files or follow staged links.
    regions, checks = json.loads(entry.evidence)
    for relative, data in entry.files:
        write_atomic(root / relative, data)
    for item in regions:
        if item.get("mask"):
            item["mask"] = str(root / item["mask"])
    return image, regions, checks
