"""One-shot, private voice questions. Only a worker can call Saaras."""

import asyncio
import base64
import io
import json
import wave
from threading import Event, Thread
from typing import Annotated

import httpx
from dotenv import dotenv_values
from fastapi import Depends, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from .accounts import Key, browser_write
from .control import ControlError
from .languages import Language
from .paid import STT, digest
from .wake import IdlePoll, notify_workers

_RATE = 16_000
_MAX_WAV = 44 + 26 * _RATE * 2
_TIMEOUT = "Voice input timed out. You can type your question instead."


def _clip(data: bytes) -> bytes:
    """Accept mono PCM16 and discard any metadata before leaving the gateway."""
    try:
        with wave.open(io.BytesIO(data), "rb") as source:
            count = source.getnframes()
            if source.getparams()[:3] != (1, 2, _RATE) or not _RATE // 4 <= count <= 26 * _RATE:
                raise ValueError
            pcm = source.readframes(count)
            if len(pcm) != 2 * count:
                raise ValueError
    except (wave.Error, EOFError, RuntimeError, ValueError):
        raise ValueError("Invalid microphone clip") from None
    output = io.BytesIO()
    with wave.open(output, "wb") as target:
        target.setparams((1, 2, _RATE, 0, "NONE", "not compressed"))
        target.writeframes(pcm)
    return output.getvalue()


def install_dictation(app, service, env, auth):
    @app.post("/v1/dictation")
    async def dictate(
        request: Request,
        key: Key,
        language: Annotated[Language, Header(alias="X-Chalk-Language")],
        owner: str = Depends(auth),
    ):
        browser_write(request)
        if env.get("CHALK_ENABLE_PAID") != "1":
            raise HTTPException(403, "Voice input is disabled.")
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "audio/wav":
            raise HTTPException(415, "Record a WAV clip.")
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > _MAX_WAV:
                raise HTTPException(413, "Keep your recording under 26 seconds.")
            data.extend(chunk)
        try:
            wav = _clip(bytes(data))
        except ValueError:
            raise HTTPException(422, "Record a short question and try again.") from None
        try:
            async with asyncio.timeout(24):
                result = await run_in_threadpool(
                    service.call,
                    "dictate",
                    owner=owner,
                    key=digest(key.encode()),
                    language=language,
                    audio=base64.b64encode(wav).decode("ascii"),
                    sha256=digest(wav),
                )
                notify_workers(env)
                while True:
                    await asyncio.sleep(0.25)
                    row = await run_in_threadpool(
                        service.call, "dictationStatus", owner=owner, id=result["id"]
                    )
                    match row["status"]:
                        case "complete":
                            return {"transcript": row["transcript"]}
                        case "queued" | "running":
                            continue
                        case "expired":
                            raise HTTPException(504, _TIMEOUT)
                        case "silent":
                            raise HTTPException(422, "No speech detected. Try speaking closer.")
                        case _:
                            raise HTTPException(503, "Voice input is unavailable. Try typing.")
        except TimeoutError:
            raise HTTPException(504, _TIMEOUT) from None


def _transcribe(client, key, claim):
    # The Convex claim is the paid operation record. The narration receipt
    # store is deliberately avoided here so microphones never reach disk.
    audio = base64.b64decode(claim["audio"], validate=True)
    if len(audio) > _MAX_WAV or digest(audio) != claim["sha256"] or _clip(audio) != audio:
        raise ValueError
    with client.stream(
        "POST",
        STT,
        headers={"api-subscription-key": key, "accept-encoding": "identity"},
        data={"model": "saaras:v4", "mode": "transcribe", "language_code": claim["language"]},
        files={"file": ("question.wav", audio, "audio/wav")},
    ) as response:
        response.raise_for_status()
        raw = bytearray()
        for chunk in response.iter_bytes(65536):
            if len(raw) + len(chunk) > 65536:
                raise ValueError
            raw.extend(chunk)
    text = json.loads(raw)["transcript"]
    if not isinstance(text, str) or len(text) > 2000 or key in text:
        raise ValueError
    text.encode("utf-8")  # Reject invalid surrogate pairs before the control request.
    return text.strip()


def _process_one(service, client, key):
    claim = service.call("claimDictation")
    if not claim:
        return False
    try:
        text = _transcribe(client, key, claim)
        result = {"status": "complete", "transcript": text} if text else {"status": "silent"}
    except (httpx.HTTPError, TypeError, KeyError, ValueError):
        result = {"status": "failed"}
    service.call("finishDictation", id=claim["id"], lease=claim["lease"], **result)
    return True


def start_dictation(service, env, *, transport=None):
    """Serve recordings even while the main worker is encoding a long movie."""
    if env.get("CHALK_ENABLE_PAID") != "1":
        return lambda: None
    key = env.get("SARVAM_API_KEY")
    if key is None:
        key = dotenv_values(".env", encoding="utf-8-sig", interpolate=False).get("SARVAM_API_KEY")
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        return lambda: None
    stop = Event()
    idle = IdlePoll(env, 0.6, stop, max_idle=8)

    def listen():
        with httpx.Client(
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(12, connect=3, write=3),
        ) as client:
            while not stop.is_set():
                try:
                    if not _process_one(service, client, key):
                        idle.wait()
                except ControlError:
                    # A lost submission or receipt is never put back on the queue.
                    stop.wait(2)

    thread = Thread(target=listen, name="dictation", daemon=True)
    thread.start()

    def shutdown():
        stop.set()
        thread.join()

    return shutdown
