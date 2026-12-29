from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path


def _json(path: Path, data: object) -> None:
    from .atomic_file import write_atomic

    # Keep JSON image prompt bytes identical to the native input on Windows too.
    write_atomic(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _hash(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
