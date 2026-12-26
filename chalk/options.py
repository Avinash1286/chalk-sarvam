"""Settings shared by the HTTP gateway and voice and illustration workers."""

from typing import Literal, Self, get_args

from pydantic import Field, model_validator

from .languages import DEFAULT_LANGUAGE, LANGUAGES, Language
from .lesson import Contract, Duration, LessonRequest, Pace

type Quality = Literal["high", "medium"]


class ArtworkAndSpeech(Contract):
    quality: Quality = "high"
    language: Language = DEFAULT_LANGUAGE
    voice: str = Field(default_factory=lambda data: LANGUAGES[data["language"]].default_voice)

    @model_validator(mode="after")
    def available(self) -> Self:
        if self.voice not in LANGUAGES[self.language].voices:
            raise ValueError("Choose a listed Bulbul voice for this language.")
        return self


class Generation(LessonRequest, ArtworkAndSpeech):
    language: Language = DEFAULT_LANGUAGE

    def planner_request(self):
        return LessonRequest(
            topic=self.topic, seconds=self.seconds, pace=self.pace, language=self.language
        )


class Preferences(ArtworkAndSpeech):
    seconds: Duration = 60
    pace: Pace = "normal"
    revision: int = Field(default=0, ge=0)


def catalog(enabled: bool):
    return {
        "generation_enabled": enabled,
        "languages": [
            {
                "code": code,
                "name": profile.name,
                "native_name": profile.native_name,
                "default_voice": profile.default_voice,
            }
            for code, profile in LANGUAGES.items()
        ],
        "voices": [
            {"id": key, "name": name, "language": code}
            for code, profile in LANGUAGES.items()
            for key, name in profile.voices.items()
        ],
        "qualities": get_args(Quality.__value__),
        "paces": get_args(Pace.__value__),
        "durations": get_args(Duration.__value__),
    }
