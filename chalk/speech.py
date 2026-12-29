"""Bulbul narration and Saaras word timing on the same unmodified PCM samples."""

import base64
import io
import json
import re
import sys
import wave
from array import array
from collections.abc import Iterator
from pathlib import Path

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .alignment import SAMPLE_RATE
from .languages import DEFAULT_LANGUAGE, DEFAULT_VOICE, Language
from .paid import STT, TTS, exchange
from .planning import PACE_ADJUSTMENT
from .run import RunError

_PACE = {"slow": 0.9, "normal": 1.0, "brisk": 1.1}
# Voice-specific estimates from the English and Hindi trials, targeting 132 wpm.
# Set pace before synthesis, never stretch the recorded PCM.
_VOICE_PACE = {
    DEFAULT_VOICE: 0.93,
    "ishita_hi_edtech": 0.86,
    "harpreet_pa_narration": 0.80,
}
_TEXT_LIMIT = 2_500
_CLIP_FRAMES = 30 * SAMPLE_RATE


def read_pcm(wav: bytes) -> bytes:
    try:
        with wave.open(io.BytesIO(wav), "rb") as source:
            if source.getparams()[:3] != (1, 2, SAMPLE_RATE):
                raise RunError("Expected mono PCM16 narration at 24 kHz.")
            count = source.getnframes()
            frames = source.readframes(count)
            if not count or len(frames) != 2 * count:
                raise RunError("Narration WAV is empty or truncated.")
            return frames
    except (wave.Error, EOFError, RuntimeError, ValueError):
        raise RunError("Could not decode the narration WAV.") from None


def write_wav(pcm: bytes) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as stream:
        stream.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        stream.writeframes(pcm)
    return buffer.getvalue()


def _sections(text: str) -> list[str]:
    """Prefer full sentences when a long script exceeds Bulbul's request size."""
    sections = []
    while len(text) > _TEXT_LIMIT:
        window = text[: _TEXT_LIMIT + 1]
        cuts = [m.start() for m in re.finditer(r"(?<=[.!?।॥])\s", window)]
        if not cuts:
            cuts = [m.start() for m in re.finditer(r"\s", window)]
        if not cuts:
            raise RunError("A single word exceeds Bulbul's text limit.")
        sections.append(text[: cuts[-1]].rstrip())
        text = text[cuts[-1] :].lstrip()
    return [*sections, text]


def lesson_pace(voice: str, pace: str, spoken: int, target: int) -> float:
    """Fit one natural delivery rate to the whole lesson before recording."""
    base = _PACE[pace] * _VOICE_PACE.get(voice, 1.0)
    # Bound the correction to keep an unusually long script intelligible.
    adjustment = min(1 + PACE_ADJUSTMENT, max(1 - PACE_ADJUSTMENT, spoken / target))
    return round(base * adjustment, 2)


def narrate(
    *,
    client: httpx.Client,
    key: str,
    script: str,
    voice: str,
    pace: float,
    directory: Path,
    language: Language = DEFAULT_LANGUAGE,
    units: list[str] | None = None,
) -> bytes:
    """Return a single WAV. Each request has a separate replayable receipt."""
    if not script.strip() or not voice.strip() or not 0.5 <= pace <= 2:
        raise RunError("Provide narration, a Bulbul speaker and a supported pace.")
    parts = []
    if units is not None and " ".join(units).split() != script.split():
        raise RunError("Spoken units must cover the exact scene narration.")
    lines = units if units is not None else [script.strip()]
    sections = [text for line in lines for text in _sections(line)]
    for i, text in enumerate(sections, 1):
        response = exchange(
            directory / f"chunk-{i:02d}",
            client=client,
            key=key,
            url=TTS,
            body={
                "model": "bulbul:v4-flash",
                "language_code": language,
                "speaker": voice,
                "text": text,
                "pace": pace,
                "speech_sample_rate": SAMPLE_RATE,
                "output_audio_codec": "wav",
            },
        )
        try:
            audios = json.loads(response)["audios"]
            if not isinstance(audios, list) or len(audios) != 1:
                raise ValueError
            audio = base64.b64decode(audios[0], validate=True)
        except (ValueError, KeyError, TypeError):
            raise RunError("Bulbul did not return one base64 audio clip.") from None
        parts.append(read_pcm(audio))
    return write_wav(b"".join(parts))


def _quiet_frame(pcm: bytes) -> int:
    """Choose the center of the quietest 40 ms window, preferring later ties."""
    step = SAMPLE_RATE // 25
    samples = array("h", pcm)
    if sys.byteorder != "little":
        samples.byteswap()

    def energy(pos: int) -> int:
        return sum(s * s for s in samples[pos : pos + step])

    return min(range(len(samples) - step, -1, -step), key=energy) + step // 2


def _clips(pcm: bytes) -> Iterator[tuple[int, bytes]]:
    """Cut on quiet windows, keeping every frame exactly once."""
    start = 0
    frames = len(pcm) // 2
    while frames - start > _CLIP_FRAMES:
        # Keep enough context for the last clip even if only just over 30 s.
        stop = min(start + _CLIP_FRAMES, frames - 2 * SAMPLE_RATE)
        search = stop - 5 * SAMPLE_RATE
        end = search + _quiet_frame(pcm[2 * search : 2 * stop])
        yield start, pcm[2 * start : 2 * end]
        start = end
    yield start, pcm[2 * start :]


class _Word(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False, str_strip_whitespace=True)
    text: str = Field(min_length=1)
    start: float | None
    end: float | None


class _Transcript(BaseModel):
    words: list[_Word] = Field(min_length=1)


def transcribe(
    *,
    client: httpx.Client,
    key: str,
    wav: bytes,
    directory: Path,
    language: Language = DEFAULT_LANGUAGE,
) -> list[dict]:
    """Return transcript words in scene seconds, preserving unmeasured timestamps."""
    words = []
    for i, (first_frame, clip) in enumerate(_clips(read_pcm(wav)), 1):
        response = exchange(
            directory / f"chunk-{i:02d}",
            client=client,
            key=key,
            url=STT,
            body={
                "model": "saaras:v4",
                "language_code": language,
                "mode": "transcribe",
                "timestamp_granularity": "word",
            },
            audio=write_wav(clip),
        )
        try:
            transcript = _Transcript.model_validate_json(response)
        except ValidationError:
            raise RunError("Saaras did not return valid word timestamps.") from None
        offset = first_frame / SAMPLE_RATE
        duration = len(clip) / (2 * SAMPLE_RATE)
        for word in transcript.words:
            words.append(
                {
                    "text": word.text,
                    "start": None
                    if word.start is None
                    else offset + min(duration, max(0, word.start)),
                    "end": None if word.end is None else offset + min(duration, max(0, word.end)),
                }
            )
    return words
