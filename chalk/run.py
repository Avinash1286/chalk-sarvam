"""Private planner. One paid turn and at most one separately receipted correction."""

import hashlib
import json
import os
import re
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import httpx

from .authoring import auth_headers, author_key, cerebras_reply
from .control import ControlError
from .lesson import LessonPlan, LessonRequest
from .models import CEREBRAS_ENDPOINT, SARVAM_ENDPOINT, chat_endpoint, provider
from .planning import director_inputs, restore_titles
from .sarvam import MODEL, ReplyError, read_reply, request_body


class RunError(Exception):
    """An actionable message safe to display on the console."""


class PlanRejected(RunError):
    """Both planner operations returned unusable content before media work began."""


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


def materialize(
    raw: bytes,
    request: LessonRequest,
    streaming: bool,
    directory: Path,
    *,
    operation: Path | None = None,
) -> LessonPlan:
    """Revalidate recorded bytes without contacting a provider."""
    plan, metadata = read_reply(raw, request, streaming=streaming)
    restore_titles(plan, request)
    handoffs = director_inputs(plan, request)
    _save(directory / "directors.json", _encode(handoffs))
    _save((operation or directory) / "usage.json", _encode(metadata))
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
    cerebras_key: str = "",
    root: Path,
    run_id: str,
    client: httpx.Client,
    check: Callable[[], None] | None = None,
) -> LessonPlan:
    key = author_key(request.model, key, cerebras_key)
    name = provider(request.model).capitalize()
    if not key or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
        raise RunError(f"Configure {name.upper()}_API_KEY in the environment or local .env.")
    directory = run_directory(root, run_id)
    body = request_body(request)
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    except FileExistsError:
        raise RunError(
            "Run already exists. Check its local receipt before any further request."
        ) from None

    _save(directory / "brief.json", _encode(request.model_dump()))
    try:
        return _attempt(directory, directory, request, body, key, client, check)
    except ReplyError as exc:
        if str(exc) not in _CORRECTABLE:
            raise RunError(f"{name} response unusable ({exc}). No retry was sent.") from None
        feedback = exc.feedback or _CORRECTABLE[str(exc)]

    # A separate, exclusively claimed operation records the correction. Do
    # not re-open or re-submit either attempt on a retry or process restart.
    if check:
        check()
    path = directory / "receipt.json"
    original = json.loads(path.read_bytes())
    operation = directory / _CORRECTION
    operation.mkdir(mode=0o700, exist_ok=False)
    correction = request_body(request, feedback=feedback)
    try:
        plan = _attempt(operation, directory, request, correction, key, client, check)
    except ReplyError as exc:
        error = PlanRejected if str(exc) in _CORRECTABLE else RunError
        raise error(f"{name} plan correction unusable ({exc}).") from None
    original.update(
        validation=original["status"],
        status="complete",
        accepted_operation=_CORRECTION,
        correction_sha256=hashlib.sha256((operation / "receipt.json").read_bytes()).hexdigest(),
    )
    _save(path, _encode(original))
    return plan


# Uses the same wire and usage file names as the initial turn for retention.
_CORRECTION = "plan-correction"
_CORRECTABLE = {
    "invalid_plan": "Use the exact scene count, required fields and permitted sources for each scene.",
    "invalid_answer": "The answer was not one valid JSON object.",
    "empty_answer": "The answer was empty.",
    "truncated": "The answer exceeded the provider limit. Shorten each field to one concise idea.",
}


def rejected_plan_on_disk(job: str, brief: LessonRequest) -> bool:
    """Recognize pre-migration planner rejections on a colocated private worker.

    An HTTP success or a missing file is not proof. We need the matching input
    and both immutable requests, each with a definite validation outcome.
    Never infer eligibility from timeouts, lost leases or a partial asset run.
    """
    if not re.fullmatch(r"[a-z0-9]{32}", job):
        return False
    folder = Path("runs") / ("generated-" + job)
    try:
        if any((folder / name).exists() for name in ("plan.json", "directors.json", "assets")):
            return False
        if LessonRequest.model_validate_json((folder / "brief.json").read_bytes()) != brief:
            return False
        model = brief.model or MODEL
        first = None
        for op in (folder, folder / _CORRECTION):
            record = json.loads((op / "receipt.json").read_bytes())
            payload = (op / "request.json").read_bytes()
            body = json.loads(payload)
            if (
                record["status"] not in _CORRECTABLE
                or record["http_status"] != 200
                or record["model"] != model
                or record.get("endpoint", SARVAM_ENDPOINT) != chat_endpoint(brief.model)
                or record["request_sha256"] != hashlib.sha256(payload).hexdigest()
                or body["model"] != model
            ):
                return False
            if first is None:
                first = body["messages"][1]
            elif first != body["messages"][1]:
                return False
            if record.get("incomplete") is True:
                if record["status"] != "invalid_plan":
                    return False
            elif (
                record["response_sha256"]
                != hashlib.sha256((op / "response.bin").read_bytes()).hexdigest()
            ):
                return False
        return True
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return False


def read_captured_plan(directory: Path, brief: LessonRequest) -> tuple[dict, bytes, bool, int]:
    """Verify both paid operations, then return only the selected response."""

    def verified(folder: Path, record: bytes) -> tuple[dict, dict, bytes]:
        receipt = json.loads(record)
        payload = (folder / "request.json").read_bytes()
        raw = (folder / "response.bin").read_bytes()
        if (
            receipt["status"] != "complete"
            or hashlib.sha256(payload).hexdigest() != receipt["request_sha256"]
            or hashlib.sha256(raw).hexdigest() != receipt["response_sha256"]
        ):
            raise ValueError
        body = json.loads(payload)
        # Historical Sarvam receipts predate the endpoint field.
        if receipt.get("endpoint", SARVAM_ENDPOINT) != chat_endpoint(brief.model):
            raise ValueError
        if receipt.get("plan_version", 1) not in (1, 2):
            raise ValueError
        if brief.model is not None or receipt.get("title_version") == 1:
            expected = brief.model or MODEL
            if receipt["model"] != expected or body["model"] != expected:
                raise ValueError
        return receipt, body, raw

    receipt, body, raw = verified(directory, (directory / "receipt.json").read_bytes())
    if "accepted_operation" in receipt:
        folder = directory / _CORRECTION
        record = (folder / "receipt.json").read_bytes()
        if (
            receipt["accepted_operation"] != _CORRECTION
            or receipt["validation"] not in _CORRECTABLE
            or hashlib.sha256(record).hexdigest() != receipt["correction_sha256"]
        ):
            raise ValueError
        corrected, other, raw = verified(folder, record)
        if (
            corrected.get("title_version") != receipt.get("title_version")
            or corrected.get("plan_version") != receipt.get("plan_version")
            or body["messages"][1] != other["messages"][1]
            or body["stream"] != other["stream"]
        ):
            raise ValueError
    return body, raw, receipt.get("title_version") == 1, receipt.get("plan_version", 1)


def _attempt(
    directory: Path,
    run: Path,
    request: LessonRequest,
    body: dict,
    key: str,
    client: httpx.Client,
    check: Callable[[], None] | None,
) -> LessonPlan:
    payload = _encode(body)
    url = chat_endpoint(request.model)
    if body["model"] != (request.model or MODEL):
        raise RunError("The plan and selected model do not match.")
    _save(directory / "request.json", payload)
    receipt = {
        "title_version": 1,
        "plan_version": 2,
        "endpoint": url,
        "model": body["model"],
        "request_sha256": hashlib.sha256(payload).hexdigest(),
        "status": "submitted",
    }
    path = directory / "receipt.json"
    _save(path, _encode(receipt))
    started = time.perf_counter()
    try:
        with client.stream(
            "POST",
            url,
            content=payload,
            headers={**auth_headers(url, key), "content-type": "application/json"},
            follow_redirects=False,
            auth=None,
        ) as response:
            receipt["headers_ms"] = round((time.perf_counter() - started) * 1000)
            receipt["http_status"] = response.status_code
            data = bytearray()
            if response.is_success:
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
    except ControlError:
        # Deletion or lease expiry cannot prove whether the request was billed.
        receipt.update(
            status="unknown",
            elapsed_ms=round((time.perf_counter() - started) * 1000),
            failure="lease_lost",
        )
        _save(path, _encode(receipt))
        raise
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
        name = provider(request.model).capitalize()
        raise RunError(f"{name} HTTP {response.status_code}. No retry was sent.")

    raw = bytes(data)
    if key.encode() in raw:
        receipt["status"] = "sensitive_response"
        _save(path, _encode(receipt))
        raise RunError("Response could not be stored safely.")
    try:
        if url == CEREBRAS_ENDPOINT:
            raw = cerebras_reply(raw, body["model"], streaming=body["stream"])
        _save(directory / "response.bin", raw)
        receipt["response_sha256"] = hashlib.sha256(raw).hexdigest()
        plan = materialize(raw, request, body["stream"], run, operation=directory)
    except ReplyError as exc:
        receipt["status"] = str(exc)
        if exc.feedback:
            receipt["validation_detail"] = exc.feedback
        if exc.metadata:
            _save(directory / "usage.json", _encode(exc.metadata))
        _save(path, _encode(receipt))
        raise
    receipt["status"] = "complete"
    _save(path, _encode(receipt))
    return plan
