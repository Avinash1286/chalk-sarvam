"""One local claim per paid Sarvam operation, including each audio chunk."""

import hashlib
import json
import time
from pathlib import Path

import httpx

from .run import RunError, _encode, _save
from .sarvam import ENDPOINT

TTS = "https://api.sarvam.ai/text-to-speech"
STT = "https://api.sarvam.ai/speech-to-text"
TRANSLATE = "https://api.sarvam.ai/translate"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def freeze(path: Path, data: bytes) -> None:
    """Only the process holding the asset run lock can publish derived files."""
    if path.exists():
        if path.read_bytes() != data:
            raise RunError(f"Existing {path.name} differs from this run. No overwrite allowed.")
    else:
        _save(path, data)


def _cached(directory: Path, identity: dict, payload: bytes, audio: bytes | None) -> bytes:
    try:
        receipt = json.loads((directory / "receipt.json").read_bytes())
        if receipt["status"] != "complete":
            raise RunError("Unsettled Sarvam request. Inspect its receipt before continuing.")
        raw = (directory / "response.bin").read_bytes()
        if (
            all(receipt[k] == v for k, v in identity.items())
            and (directory / "request.json").read_bytes() == payload
            and (audio is None or (directory / "input.wav").read_bytes() == audio)
            and receipt["response_sha256"] == digest(raw)
        ):
            return raw
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise RunError("Sarvam record missing, changed or corrupt. No new submission.")


def exchange(
    directory: Path,
    *,
    client: httpx.Client,
    key: str,
    url: str,
    body: dict,
    audio: bytes | None = None,
) -> bytes:
    if url not in (ENDPOINT, TTS, STT, TRANSLATE) or (url == STT) != (audio is not None):
        raise RunError("Invalid Sarvam operation.")
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise RunError("Configure SARVAM_API_KEY in the environment or local .env.")
    payload = _encode(body)
    identity = {"endpoint": url, "request_sha256": digest(payload)}
    if audio is not None:
        identity["audio_sha256"] = digest(audio)
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    except FileExistsError:
        return _cached(directory, identity, payload, audio)

    _save(directory / "request.json", payload)
    headers = {"api-subscription-key": key, "accept-encoding": "identity"}
    if audio is None:
        headers["content-type"] = "application/json"
        data = {"content": payload}
    else:
        _save(directory / "input.wav", audio)
        data = {"data": body, "files": {"file": ("speech.wav", audio, "audio/wav")}}

    path = directory / "receipt.json"
    receipt = {**identity, "status": "submitted"}
    _save(path, _encode(receipt))
    started = time.perf_counter()
    try:
        with client.stream(
            "POST", url, headers=headers, follow_redirects=False, **data
        ) as response:
            receipt["http_status"] = response.status_code
            if not response.is_success:
                if 400 <= response.status_code < 500:
                    receipt["status"] = "rejected"
                raise RunError(f"Sarvam HTTP {response.status_code}. No retry was sent.")
            buf = bytearray()
            for chunk in response.iter_bytes(65536):
                if len(buf) + len(chunk) > 32 * 1024 * 1024:
                    raise RunError("Sarvam response too large to store.")
                buf.extend(chunk)
            raw = bytes(buf)
        if not raw or key.encode() in raw:
            raise RunError("Cannot safely store this Sarvam response.")
        _save(directory / "response.bin", raw)
        receipt.update(response_sha256=digest(raw), status="complete")
        return raw
    except httpx.RequestError:
        raise RunError(
            "Sarvam transport failed. Check usage before any further submission."
        ) from None
    finally:
        if receipt["status"] == "submitted":
            receipt["status"] = "unknown"
        receipt["elapsed_ms"] = round((time.perf_counter() - started) * 1000)
        _save(path, _encode(receipt))
