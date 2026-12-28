"""Local private worker. One immutable request and at most one submission per run."""

import hashlib
import json
import os
import re
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import httpx

from .control import ControlError
from .lesson import LessonPlan, LessonRequest
from .planning import director_inputs
from .sarvam import ENDPOINT, MODEL, PlanProgress, ReplyError, read_reply, request_body


class RunError(Exception):
    """An actionable message safe to display on the console."""


def _save(path: Path, data: bytes) -> None:
    # The run directory is claimed exclusively before any writes.
    fd, name = tempfile.mkstemp(dir=path.parent, suffix=".partial")
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _encode(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")


def materialize(raw: bytes, request: LessonRequest, streaming: bool, directory: Path) -> LessonPlan:
    """Revalidate recorded bytes without contacting Sarvam."""
    plan, metadata = read_reply(raw, request, streaming=streaming)
    handoffs = director_inputs(plan, request)
    _save(directory / "directors.json", _encode(handoffs))
    _save(directory / "usage.json", _encode(metadata))
    # The plan is the final commit marker. Consumers never receive partial scenes.
    _save(directory / "plan.json", _encode(plan.model_dump()))
    return plan


def run_directory(root: Path, run_id: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", run_id):
        raise RunError("Use a short run ID with lowercase letters, digits, underscores or dashes.")
    return root / run_id


def submit(
    request: LessonRequest,
    *,
    key: str,
    root: Path,
    run_id: str,
    client: httpx.Client,
    check: Callable[[], None] | None = None,
) -> LessonPlan:
    if not key or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
        raise RunError("Configure SARVAM_API_KEY in the environment or local .env.")
    directory = run_directory(root, run_id)
    body = request_body(request)
    payload = _encode(body)
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    except FileExistsError:
        raise RunError(
            "Run already exists. Check its local receipt before any further request."
        ) from None

    _save(directory / "request.json", payload)
    _save(directory / "brief.json", _encode(request.model_dump()))
    receipt = {
        "model": MODEL,
        "request_sha256": hashlib.sha256(payload).hexdigest(),
        "status": "submitted",
    }
    path = directory / "receipt.json"
    _save(path, _encode(receipt))
    started = time.perf_counter()
    try:
        with client.stream(
            "POST",
            ENDPOINT,
            content=payload,
            headers={"api-subscription-key": key, "content-type": "application/json"},
            follow_redirects=False,
        ) as response:
            receipt["headers_ms"] = round((time.perf_counter() - started) * 1000)
            receipt["http_status"] = response.status_code
            data = bytearray()
            if response.is_success:
                progress = PlanProgress()
                next_check = started + 1
                for chunk in response.iter_bytes():
                    now = time.perf_counter()
                    if check is not None and now >= next_check:
                        check()
                        next_check = now + 1
                    # A continuous trickle never hits the per-read timeout.
                    # Apply the same worker deadline to the whole planning turn.
                    if client.timeout.read is not None and now - started > client.timeout.read:
                        raise httpx.ReadTimeout("Incomplete planning stream")
                    if not data:
                        receipt["first_body_ms"] = round((time.perf_counter() - started) * 1000)
                    if len(data) + len(chunk) > 32 * 1024 * 1024:
                        raise httpx.DecodingError("Oversize response")
                    data.extend(chunk)
                    progress.feed(chunk)
    except ControlError:
        # Deletion or lease expiry cannot prove whether the request was billed.
        receipt.update(
            status="unknown",
            elapsed_ms=round((time.perf_counter() - started) * 1000),
            failure="lease_lost",
        )
        _save(path, _encode(receipt))
        raise
    except ReplyError as exc:
        receipt.update(
            status=str(exc),
            elapsed_ms=round((time.perf_counter() - started) * 1000),
            incomplete=True,
        )
        if key.encode() not in data:
            _save(directory / "response.bin", bytes(data))
            receipt["response_sha256"] = hashlib.sha256(data).hexdigest()
        _save(path, _encode(receipt))
        raise RunError("The provider exceeded the plan schema. No retry was sent.") from None
    except httpx.RequestError as exc:
        receipt["status"] = "unknown"
        receipt["elapsed_ms"] = round((time.perf_counter() - started) * 1000)
        receipt["failure"] = "timeout" if isinstance(exc, httpx.TimeoutException) else "transport"
        _save(path, _encode(receipt))
        raise RunError(
            "No complete provider response. Check usage before doing anything else."
        ) from None

    receipt["elapsed_ms"] = round((time.perf_counter() - started) * 1000)
    if not response.is_success:
        receipt["status"] = "rejected" if 400 <= response.status_code < 500 else "unknown"
        if "retry-after" in response.headers:
            receipt["retry_after"] = response.headers["retry-after"]
        _save(path, _encode(receipt))
        raise RunError(f"Sarvam HTTP {response.status_code}. No retry was sent.")

    raw = bytes(data)
    if key.encode() in raw:
        receipt["status"] = "sensitive_response"
        _save(path, _encode(receipt))
        raise RunError("Response could not be stored safely.")
    _save(directory / "response.bin", raw)
    receipt["response_sha256"] = hashlib.sha256(raw).hexdigest()
    try:
        plan = materialize(raw, request, body["stream"], directory)
    except ReplyError as exc:
        receipt["status"] = str(exc)
        _save(path, _encode(receipt))
        raise RunError(f"Sarvam response unusable ({exc}). No retry was sent.") from None
    receipt["status"] = "complete"
    _save(path, _encode(receipt))
    return plan
