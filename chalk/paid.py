"""One local claim per paid authoring, translation or speech operation."""

import hashlib
import json
import time
from pathlib import Path

import httpx

from .authoring import auth_headers, cerebras_reply
from .models import CEREBRAS_ENDPOINT, CEREBRAS_MODELS
from .run import RunError, _encode, _save
from .sarvam import ENDPOINT, ReplyError

TTS = "https://api.sarvam.ai/text-to-speech"
STT = "https://api.sarvam.ai/speech-to-text"
TRANSLATE = "https://api.sarvam.ai/translate"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def accepts_complete_length(directory: Path) -> bool:
    """Honor the original parser on replay, including a correction it already bought."""
    receipt = json.loads((directory / "receipt.json").read_bytes())
    return receipt.get("allow_complete_length") is True


def freeze(path: Path, data: bytes) -> None:
    """Only the process holding the asset run lock can publish derived files."""
    if path.exists():
        if path.read_bytes() != data:
            raise RunError(f"Existing {path.name} differs from this run. No overwrite allowed.")
    else:
        _save(path, data)


def _cached(directory: Path, identity: dict, payload: bytes, audio: bytes | None) -> bytes:
    provider = "Cerebras" if identity["endpoint"] == CEREBRAS_ENDPOINT else "Sarvam"
    try:
        receipt = json.loads((directory / "receipt.json").read_bytes())
        if receipt["status"] != "complete":
            raise RunError(f"Unsettled {provider} request. Inspect its receipt before continuing.")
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
    raise RunError(f"{provider} record missing, changed or corrupt. No new submission.")


def exchange(
    directory: Path,
    *,
    client: httpx.Client,
    key: str,
    url: str,
    body: dict,
    audio: bytes | None = None,
    timeout: httpx.Timeout | None = None,
) -> bytes:
    cerebras = url == CEREBRAS_ENDPOINT
    provider = "Cerebras" if cerebras else "Sarvam"
    if (
        url not in (ENDPOINT, CEREBRAS_ENDPOINT, TTS, STT, TRANSLATE)
        or (url == STT) != (audio is not None)
        or cerebras != (body.get("model") in CEREBRAS_MODELS)
    ):
        raise RunError("Invalid provider operation.")
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise RunError(f"Configure {provider.upper()}_API_KEY in the environment or local .env.")
    payload = _encode(body)
    identity = {"endpoint": url, "request_sha256": digest(payload)}
    if audio is not None:
        identity["audio_sha256"] = digest(audio)
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    except FileExistsError:
        return _cached(directory, identity, payload, audio)

    _save(directory / "request.json", payload)
    headers = {**auth_headers(url, key), "accept-encoding": "identity"}
    if audio is None:
        headers["content-type"] = "application/json"
        data = {"content": payload}
    else:
        _save(directory / "input.wav", audio)
        data = {"data": body, "files": {"file": ("speech.wav", audio, "audio/wav")}}

    if timeout is not None:
        data["timeout"] = timeout
    path = directory / "receipt.json"
    receipt = {**identity, "status": "submitted"}
    _save(path, _encode(receipt))
    started = time.perf_counter()
    try:
        with client.stream(
            "POST", url, headers=headers, follow_redirects=False, auth=None, **data
        ) as response:
            receipt["http_status"] = response.status_code
            if not response.is_success:
                if 400 <= response.status_code < 500:
                    receipt["status"] = "rejected"
                raise RunError(f"{provider} HTTP {response.status_code}. No retry was sent.")
            buf = bytearray()
            for chunk in response.iter_bytes(65536):
                if len(buf) + len(chunk) > 32 * 1024 * 1024:
                    raise RunError(f"{provider} response too large to store.")
                buf.extend(chunk)
            raw = bytes(buf)
        if not raw or key.encode() in raw:
            raise RunError(f"Cannot safely store this {provider} response.")
        if cerebras:
            try:
                raw = cerebras_reply(raw, body["model"], streaming=body.get("stream", False))
            except ReplyError as exc:
                receipt["status"] = str(exc)
                raise RunError(f"Cerebras response unusable ({exc}). No retry was sent.") from None
        _save(directory / "response.bin", raw)
        receipt.update(response_sha256=digest(raw), status="complete")
        if url in (ENDPOINT, CEREBRAS_ENDPOINT):
            receipt["allow_complete_length"] = True
        return raw
    except httpx.RequestError as exc:
        if isinstance(exc, (httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError)):
            receipt["failure"] = "read_interrupted"
        raise RunError(
            f"{provider} transport failed. Check usage before any further submission."
        ) from None
    finally:
        if receipt["status"] == "submitted":
            receipt["status"] = "unknown"
        receipt["elapsed_ms"] = round((time.perf_counter() - started) * 1000)
        _save(path, _encode(receipt))
