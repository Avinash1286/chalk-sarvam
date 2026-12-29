"""Session-scoped Sarvam speech. A failed or interrupted utterance is never replayed."""

import asyncio
import base64
import json
import logging
from collections.abc import AsyncIterator, Awaitable
from contextlib import suppress
from typing import Self
from urllib.parse import urlencode

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import InvalidStatus, WebSocketException

from .alignment import SAMPLE_RATE
from .languages import LANGUAGES

# WebSocket debug logs include headers, query terms, transcripts and raw audio.
_LOG = logging.Logger("chalk.live_speech")
_LOG.disabled = True


class SpeechError(RuntimeError):
    """A stable error code and message safe to forward to Studio."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(
            {
                "auth": "Speech access is unavailable.",
                "quota": "The speech provider's usage limit was reached.",
                "input": "Unsupported language, voice, text or audio.",
                "timeout": "The speech provider took too long to respond.",
                "protocol": "The speech provider returned an unexpected response.",
                "closed": "The speech connection is closed.",
                "busy": "The previous utterance is still playing.",
                "unavailable": "The speech service is unavailable.",
            }[code]
        )


def _rejected(status: object) -> SpeechError:
    if status in (401, 403, "invalid_subscription_key"):
        return SpeechError("auth")
    if status in (402, 429, "rate_limit_exceeded", "quota_exceeded"):
        return SpeechError("quota")
    if status in (400, 422, "invalid_request", "invalid_model"):
        return SpeechError("input")
    if status in (408, 504, "inactivity_timeout"):
        return SpeechError("timeout")
    return SpeechError("unavailable")


class _DirectConnect(connect):
    def process_redirect(self, exc: Exception) -> Exception:
        # Never forward the subscription header to a redirect target.
        return exc


async def _wait[T](operation: Awaitable[T], seconds: float) -> T:
    try:
        async with asyncio.timeout(seconds):
            return await operation
    except TimeoutError:
        raise SpeechError("timeout") from None
    except InvalidStatus as exc:
        raise _rejected(exc.response.status_code) from None
    except (OSError, WebSocketException):
        raise SpeechError("unavailable") from None


class _Stream:
    def __init__(self, key: str, language: str, endpoint: str, params: dict):
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            raise SpeechError("auth")
        if language not in LANGUAGES:
            raise SpeechError("input")
        self._key = key
        self._url = f"wss://api.sarvam.ai/{endpoint}/ws?{urlencode(params)}"
        self._ws: ClientConnection | None = None

    async def __aenter__(self) -> Self:
        if not self._key:
            raise SpeechError("closed")
        key, self._key = self._key, ""
        self._ws = await _wait(
            _DirectConnect(
                self._url,
                additional_headers={"api-subscription-key": key},
                proxy=None,
                compression=None,
                logger=_LOG,
                max_size=4 * 1024 * 1024,
                max_queue=8,
                close_timeout=1,
            ),
            10,
        )
        try:
            await self._ready()
            return self
        except BaseException:
            await self._close()
            raise

    async def _ready(self) -> None:
        raise NotImplementedError

    async def _close(self) -> None:
        ws, self._ws = self._ws, None
        if ws is not None:
            with suppress(SpeechError):
                await _wait(ws.close(), 2)

    async def __aexit__(self, *exc) -> None:
        await self._close()

    async def _send(self, data: bytes | dict) -> None:
        if not self._ws:
            raise SpeechError("closed")
        raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False)
        await _wait(self._ws.send(raw), 5)

    async def _read(self, seconds: float) -> dict:
        if not self._ws:
            raise SpeechError("closed")
        raw = await _wait(self._ws.recv(), seconds)
        try:
            message = json.loads(raw)
        except (ValueError, RecursionError):
            raise SpeechError("protocol") from None
        if not isinstance(message, dict):
            raise SpeechError("protocol")
        if message.get("event") == "error":
            raise _rejected(message.get("status_code") or message.get("code"))
        return message


class Ear(_Stream):
    """Saaras v4. One binary PCM sender and one event reader per microphone session."""

    def __init__(self, key: str, language: str, keyterms: list[str]):
        params = {
            "model": "saaras:v4",
            "mode": "transcribe",
            # Only realtime STT uses or-IN. REST STT and Bulbul use od-IN.
            "language_code": "or-IN" if language == "od-IN" else language,
            "stream_type": "fast",
            "encoding": "linear16",
            "sample_rate": 16000,
            "endpointing": "vad",
            "silence_duration_ms": 650,
            "min_speech_duration_ms": 200,
        }
        terms = list(dict.fromkeys(t.strip() for t in keyterms if 0 < len(t.strip()) <= 64))[:50]
        if terms:
            params["keyterms"] = json.dumps(terms, ensure_ascii=False, separators=(",", ":"))
        super().__init__(key, language, "speech-to-text-realtime", params)
        self._ended = False

    async def _ready(self) -> None:
        if (await self._read(10)).get("event") != "session.begin":
            raise SpeechError("protocol")

    async def send(self, pcm: bytes) -> None:
        """Send up to 500 ms of 16 kHz mono signed 16-bit little-endian samples."""
        if self._ended:
            raise SpeechError("closed")
        if not isinstance(pcm, bytes) or not pcm or len(pcm) % 2 or len(pcm) > 16000:
            raise SpeechError("input")
        await self._send(pcm)

    async def events(self) -> AsyncIterator[dict[str, str]]:
        kinds = {
            "vad.speech_start": "start",
            "transcript.partial": "partial",
            "transcript.final": "final",
        }
        finalized = set()
        while not self._ended:
            message = await self._read(65)
            event = message.get("event")
            if event == "session.end":
                self._ended = True
                return
            if event in ("vad.speech_end", "pong", "config.updated"):
                continue
            idx = message.get("utterance_idx")
            if not isinstance(event, str) or event not in kinds or type(idx) is not int or idx < 0:
                raise SpeechError("protocol")
            if idx in finalized:
                continue
            kind = kinds[event]
            text = "" if kind == "start" else message.get("text")
            if not isinstance(text, str):
                raise SpeechError("protocol")
            if kind == "final":
                finalized.add(idx)
            # An empty final still closes a detected utterance and retracts
            # any hypothesis already shown to the learner.
            if kind != "partial" or text.strip():
                yield {"type": kind, "id": str(idx), "text": text.strip()}

    async def __aexit__(self, *exc) -> None:
        # Once the reader has stopped, let Sarvam finalize billing. Discard trailing words.
        try:
            if self._ws and not self._ended:
                with suppress(SpeechError, TimeoutError):
                    async with asyncio.timeout(1):
                        await self._send({"event": "end"})
                        while (await self._read(1)).get("event") != "session.end":
                            pass
        finally:
            await self._close()


class Voice(_Stream):
    """Bulbul v4 Flash. Stream one phrase at a time as 24 kHz mono PCM16."""

    def __init__(self, key: str, language: str, speaker: str):
        super().__init__(
            key,
            language,
            "text-to-speech",
            {"model": "bulbul:v4-flash", "send_completion_event": "true"},
        )
        if speaker not in LANGUAGES[language].voices:
            raise SpeechError("input")
        self._config = {
            "language_code": language,
            "speaker": speaker,
            "output_audio_codec": "linear16",
            "speech_sample_rate": SAMPLE_RATE,
        }
        self._speaking = False

    async def _ready(self) -> None:
        await self._send({"type": "config", "data": self._config})

    async def say(self, text: str) -> AsyncIterator[bytes]:
        if self._speaking:
            raise SpeechError("busy")
        if not text.strip() or len(text) > 2500:
            raise SpeechError("input")
        self._speaking = True
        complete = False
        heard = False
        try:
            await self._send({"type": "text", "data": {"text": text}})
            await self._send({"type": "flush"})
            deadline = asyncio.get_running_loop().time() + 60
            while True:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise SpeechError("timeout")
                message = await self._read(min(15, remaining))
                kind, data = message.get("type"), message.get("data")
                if not isinstance(data, dict):
                    raise SpeechError("protocol")
                if kind == "error":
                    raise _rejected(data.get("code"))
                if kind == "event" and data.get("event_type") == "final" and heard:
                    complete = True
                    return
                if kind != "audio" or data.get("content_type") != "audio/pcm":
                    raise SpeechError("protocol")
                try:
                    pcm = base64.b64decode(data.get("audio"), validate=True)
                except (TypeError, ValueError):
                    raise SpeechError("protocol") from None
                if not pcm or len(pcm) % 2:
                    raise SpeechError("protocol")
                heard = True
                yield pcm
        finally:
            # No server-side cancel. A partial reply must never bleed into the next turn.
            if not complete:
                await self._close()
            self._speaking = False
