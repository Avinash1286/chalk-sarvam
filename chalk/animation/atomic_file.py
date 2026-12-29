"""Publish complete worker files while Windows readers briefly hold the previous version."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from uuid import uuid4


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Unique per-call temporary filename prevents concurrent threads from colliding on .tmp.
    temporary = path.with_name(
        f"{path.name}.{os.getpid()}.{threading.get_ident()}.{uuid4().hex[:8]}.tmp"
    )
    try:
        temporary.write_bytes(data)
        for attempt in range(8):
            try:
                temporary.replace(path)
                return
            except PermissionError as exc:
                if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == 7:
                    raise
                time.sleep(0.01 * 2 ** min(attempt, 5))
    finally:
        temporary.unlink(missing_ok=True)
