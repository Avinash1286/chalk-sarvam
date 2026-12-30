"""Generate one complete board. Only status and delivery GETs are repeatable."""

import io
import json
import os
import re
import time
from collections.abc import Callable
from pathlib import Path

import httpx
from PIL import Image

from .paid import digest, freeze
from .run import RunError, _encode, _save

MODEL = "p-image-2"
ENDPOINT = "https://api.pruna.ai/v1/predictions"
SIZE = (1536, 864)
MAX_PNG = 24 * 1024 * 1024
MAX_JSON = 1024 * 1024


class _FailedPrediction(RunError):
    """Pruna reported a terminal failure on an accepted request."""


def _object(data: bytes | str) -> dict:
    try:
        obj = json.loads(data)
    except (ValueError, RecursionError):
        obj = None
    if not isinstance(obj, dict) or not obj:
        raise RunError("Expected a JSON object for the Pruna board.")
    return obj


def _read(path: Path, limit: int = MAX_JSON) -> bytes:
    try:
        with path.open("rb") as file:
            data = file.read(limit + 1)
    except OSError:
        raise RunError(
            "Incomplete Pruna record. Check the private run before continuing."
        ) from None
    if len(data) > limit:
        raise RunError("Pruna record exceeds its size limit.")
    return data


def _body(response: httpx.Response, limit: int, key: str) -> bytes:
    if response.headers.get("content-encoding", "identity") != "identity":
        raise RunError("Unexpected compression in the Pruna response.")
    buffer = bytearray()
    for chunk in response.iter_bytes(64 * 1024):
        if len(buffer) + len(chunk) > limit:
            raise RunError("Pruna response exceeds its size limit.")
        buffer.extend(chunk)
    if key.encode() in buffer:
        raise RunError("Pruna response could not be stored safely.")
    return bytes(buffer)


def _delivery(url: object) -> str:
    # Never follow provider-supplied status URLs or send apikey to another origin.
    if isinstance(url, list) and len(url) == 1:
        url = url[0]
    if isinstance(url, str) and url.startswith("/v1/"):
        url = "https://api.pruna.ai" + url
    if (
        not isinstance(url, str)
        or len(url) > 2048
        or not re.fullmatch(
            re.escape(ENDPOINT) + r"/delivery/[\w-][\w.-]*(?:/[\w-][\w.-]*)*", url, re.ASCII
        )
    ):
        raise RunError("Invalid Pruna delivery address.")
    return url


def _verify_png(raw: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(raw), formats=["PNG"]) as image:
            if image.size != SIZE or image.is_animated:
                raise RunError("Expected a single 1536 x 864 Pruna board.")
            image.verify()
        with Image.open(io.BytesIO(raw), formats=["PNG"]) as image:
            image.load()
    except (OSError, ValueError, EOFError, SyntaxError, Image.DecompressionBombError):
        raise RunError("Invalid Pruna PNG.") from None
    return raw


def _prediction_id(data: dict) -> str:
    pid = data.get("id")
    if not isinstance(pid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", pid):
        raise RunError("Pruna did not return a valid prediction ID. Check usage before continuing.")
    if data.get("model", MODEL) != MODEL:
        raise RunError("Unexpected Pruna model.")
    return pid


def _restore_acceptance(record: dict, accepted: Path) -> None:
    # A crash between committing the ID and publishing the exact reply leaves
    # both in the same atomic receipt. Validate before restoring the reply.
    pending = record.get("pending_reply")
    raw = pending.encode() if isinstance(pending, str) else _read(accepted)
    if digest(raw) != record.get("response_sha256") or _prediction_id(_object(raw)) != record.get(
        "prediction_id"
    ):
        raise RunError("Invalid Pruna acceptance receipt.")
    if pending is not None:
        freeze(accepted, raw)
        record.pop("pending_reply")


def _poll(client: httpx.Client, headers: dict, pid: str, directory: Path) -> str:
    # Only bound consecutive status-service errors. A queued or processing
    # prediction is healthy, and every status GET rechecks the worker lease.
    error_deadline = None
    url = f"{ENDPOINT}/status/{pid}"
    while True:
        with client.stream("GET", url, headers=headers, follow_redirects=False) as response:
            if response.status_code == 429 or response.status_code >= 500:
                if error_deadline is None:
                    error_deadline = time.monotonic() + 120
                delay = response.headers.get("retry-after", "2")
                if not re.fullmatch(r"[0-9]{1,6}", delay):
                    break
                wait = max(1, int(delay))
                if time.monotonic() + wait >= error_deadline:
                    break
            elif response.status_code != 200:
                raise RunError(f"Pruna status HTTP {response.status_code}. Resume this run later.")
            else:
                raw = _body(response, MAX_JSON, headers["apikey"])
                state = _object(raw)
                if state.get("id", pid) != pid or state.get("model", MODEL) != MODEL:
                    raise RunError("Mismatched Pruna prediction.")
                phase = state.get("status")
                if phase not in ("queued", "pending", "starting", "processing"):
                    _save(directory / "status.json", raw)
                    if phase in ("failed", "canceled", "cancelled"):
                        raise _FailedPrediction(
                            "Pruna prediction failed or was cancelled. No retry was sent."
                        )
                    if phase != "succeeded":
                        raise RunError("Unexpected Pruna prediction status.")
                    return _delivery(state.get("generation_url") or state.get("output"))
                error_deadline = None
                wait = 1
        time.sleep(wait)
    raise RunError(f"Pruna status HTTP {response.status_code}. Resume this run later.")


def _download(client: httpx.Client, headers: dict, delivery: str) -> bytes:
    with client.stream("GET", delivery, headers=headers, follow_redirects=False) as response:
        if response.status_code != 200:
            raise RunError(f"Pruna download HTTP {response.status_code}. Resume this run later.")
        if response.headers.get("content-type", "").split(";")[0].lower() != "image/png":
            raise RunError("Expected a PNG from Pruna.")
        raw = _verify_png(_body(response, MAX_PNG, headers["apikey"]))
        # Normalize only a new delivery. Old, already bound receipts are immutable.
        # The renderer owns every RGB pixel, including ink with nonopaque alpha.
        with Image.open(io.BytesIO(raw), formats=["PNG"]) as image:
            if image.mode == "RGB" and "transparency" not in image.info:
                return raw
            output = io.BytesIO()
            image.convert("RGB").save(output, "PNG", compress_level=2)
            return output.getvalue()


def _upload(client: httpx.Client, key: str, original: bytes, directory: Path) -> str:
    """Bind one Pruna file ID to this PNG before submitting its optional edit."""
    endpoint = "https://api.pruna.ai/v1/files"
    payload = _encode({"source_sha256": digest(_verify_png(original)), "endpoint": endpoint})
    receipt = directory / "receipt.json"
    request = directory / "request.json"
    response_file = directory / "response.bin"
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    except FileExistsError:
        record = _object(_read(receipt))
        if (
            record.get("status") != "complete"
            or record.get("request_sha256") != digest(payload)
            or _read(request) != payload
        ):
            raise RunError(
                "Pruna upload is unsettled or changed. No upload was repeated."
            ) from None
        raw = _read(response_file)
        if digest(raw) != record.get("response_sha256"):
            raise RunError("Pruna upload receipt mismatch.") from None
    else:
        _save(request, payload)
        record = {"status": "submitted", "request_sha256": digest(payload)}
        _save(receipt, _encode(record))
        started = time.perf_counter()
        try:
            with client.stream(
                "POST",
                endpoint,
                headers={"apikey": key, "Accept-Encoding": "identity"},
                files={"content": ("scene.png", original, "image/png")},
                follow_redirects=False,
            ) as response:
                record["http_status"] = response.status_code
                if response.status_code not in (200, 201):
                    if 400 <= response.status_code < 500:
                        record["status"] = "rejected"
                    raise RunError("Pruna upload failed. No retry was sent.")
                raw = _body(response, MAX_JSON, key)
            _save(response_file, raw)
            record.update(status="complete", response_sha256=digest(raw))
        except httpx.RequestError:
            raise RunError("Pruna upload uncertain. No retry was sent.") from None
        finally:
            if record["status"] == "submitted":
                record["status"] = "unknown"
            record["elapsed_ms"] = round((time.perf_counter() - started) * 1000)
            _save(receipt, _encode(record))
    file_id = _object(raw).get("id")
    if not isinstance(file_id, str) or not re.fullmatch(
        r"[A-Za-z0-9_-]{1,160}(?:\.[A-Za-z0-9]{1,8})?", file_id
    ):
        raise RunError("Invalid Pruna file identifier.")
    return endpoint + "/" + file_id


def _terminal_edit_failure(directory: Path, record: dict) -> bool:
    """An accepted edit can fail at the provider while fetching its uploaded input."""
    raw = _read(directory / "status.json")
    if digest(raw) != record.get("failure_sha256"):
        return False
    state = _object(raw)
    # The status GET is tied to the saved prediction ID. An upstream file fetch
    # can fail with no ID in the body. Match only that explicit terminal shape.
    # Never follow the quoted URL, ignore moderation or repeat the edit.
    if (
        state.get("id", record.get("prediction_id")) == record.get("prediction_id")
        and state.keys() <= {"id", "status", "status_code", "message", "error", "moderation"}
        and state.get("status") == "failed"
        and state.get("status_code") == 500
        and state.get("message") == "Prediction failed"
        and state.get("moderation") is None
        and isinstance(state.get("error"), str)
        and re.fullmatch(
            r"Input validation error: 500 Server Error: Internal Server Error for url: https://\S+",
            state["error"],
        )
    ):
        return True
    return (
        state.get("id") == record.get("prediction_id")
        and state.get("status") in ("failed", "canceled", "cancelled")
        and all(k in {"id", "status"} or v is None or v == "" for k, v in state.items())
    )


def generate(
    *,
    client: httpx.Client,
    key: str,
    prompt: str,
    quality: str,
    directory: Path,
    original: bytes | None = None,
    on_accepted: Callable[[], None] | None = None,
) -> bytes:
    """Reserve one submission and resume a previously accepted prediction by its ID."""
    if quality not in ("medium", "high"):
        raise RunError("Expected medium or high board quality.")
    _object(prompt)
    data = {
        "prompt": prompt,
        "prompt_upsampling": True,
        "mode": "quality" if quality == "high" else "speed",
        "aspect_ratio": "custom",
        "width": SIZE[0],
        "height": SIZE[1],
        "output_format": "png",
        "enable_safety_filter": True,
    }
    if original is not None:
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            raise RunError("Configure PRUNA_API_KEY in the environment or local .env.")
        upload = directory.parent / "upload"
        if directory.exists() and any(directory.iterdir()) and not upload.exists():
            raise RunError("Missing original upload. No repeat allowed.")
        data["images"] = [_upload(client, key, original, upload)]
    payload = _encode({"input": data})
    if len(payload) > MAX_JSON or (key and key.encode() in payload):
        raise RunError("Pruna prompt could not be stored safely.")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    request = directory / "request.json"
    receipt = directory / "receipt.json"
    accepted = directory / "accepted.json"
    board = directory / "board.png"
    request_digest = digest(payload)
    if any(directory.iterdir()):
        record = _object(_read(receipt, limit=3 * MAX_JSON))
        if (
            record.get("request_sha256") != request_digest
            or record.get("model") != MODEL
            or not isinstance(record.get("elapsed_ms"), int)
            or _read(request) != payload
        ):
            raise RunError("Pruna request changed. Use the original scene and settings.")
        if (
            original is not None
            and record.get("status") == "failed"
            and _terminal_edit_failure(directory, record)
        ):
            _restore_acceptance(record, accepted)
            return original
        if record.get("status") not in ("accepted", "complete"):
            raise RunError("Pruna submission already recorded. Check usage before continuing.")
        _restore_acceptance(record, accepted)
        if record["status"] == "complete":
            data = _read(board, MAX_PNG)
            if digest(data) != record.get("board_sha256"):
                raise RunError("Pruna board digest mismatch.")
            return _verify_png(data)
    else:
        record = {
            "model": MODEL,
            "status": "new",
            "request_sha256": request_digest,
            "elapsed_ms": 0,
        }

    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise RunError("Configure PRUNA_API_KEY in the environment or local .env.")
    headers = {"apikey": key, "Accept-Encoding": "identity"}
    started = time.perf_counter()
    previous = record["elapsed_ms"]

    def checkpoint() -> None:
        record["elapsed_ms"] = previous + round((time.perf_counter() - started) * 1000)
        _save(receipt, _encode(record))

    if record["status"] == "new":
        # The immutable request is also an exclusive, never-released claim for this paid POST.
        try:
            with request.open("xb") as claim:
                claim.write(payload)
                claim.flush()
                os.fsync(claim.fileno())
        except FileExistsError:
            raise RunError("Another worker has already submitted this board.") from None
        record["status"] = "submitted"
        checkpoint()
    try:
        if record["status"] == "submitted":
            record["status"] = "unknown"
            with client.stream(
                "POST",
                ENDPOINT,
                content=payload,
                follow_redirects=False,
                headers={**headers, "Content-Type": "application/json", "Model": MODEL},
            ) as response:
                record["http_status"] = response.status_code
                raw = _body(response, MAX_JSON, key)
                record["response_sha256"] = digest(raw)
                if not response.is_success:
                    _save(directory / "error.bin", raw)
                    if 400 <= response.status_code < 500:
                        record["status"] = "rejected"
                    raise RunError(f"Pruna HTTP {response.status_code}. No retry was sent.")
                try:
                    reply = raw.decode()
                    record["prediction_id"] = _prediction_id(_object(reply))
                except (UnicodeDecodeError, RunError):
                    _save(directory / "error.bin", raw)
                    raise RunError(
                        "Invalid Pruna acceptance. Check usage before continuing."
                    ) from None
                record["status"] = "accepted"
                record["pending_reply"] = reply
                checkpoint()
                _save(accepted, raw)
                record.pop("pending_reply")
                checkpoint()
        if on_accepted:
            on_accepted()
        url = _poll(client, headers, record["prediction_id"], directory)
        image = _download(client, headers, url)
        _save(board, image)
        record.update(status="complete", board_sha256=digest(image))
        return image
    except _FailedPrediction:
        record["status"] = "failed"
        if original is not None:
            record["failure_sha256"] = digest(_read(directory / "status.json"))
            if _terminal_edit_failure(directory, record):
                return original
        raise
    except httpx.RequestError:
        if record["status"] == "accepted":
            raise RunError(
                "Pruna transfer interrupted. Resume this run to fetch the board."
            ) from None
        raise RunError("Pruna submission uncertain. Check usage before continuing.") from None
    finally:
        checkpoint()
