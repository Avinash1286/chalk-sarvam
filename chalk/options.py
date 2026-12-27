"""Settings shared by the HTTP gateway and voice and illustration workers."""

from typing import Literal, Self, get_args

from pydantic import Field, model_validator

from .languages import DEFAULT_LANGUAGE, LANGUAGES, Language
from .lesson import ConceptId, Contract, Duration, LessonRequest, Pace, StudyMode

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


class StudySelection(Contract):
    document: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,100}$")
    mode: StudyMode
    concepts: list[ConceptId] = Field(max_length=28)
    first: int | None = Field(default=None, ge=1, exclude_if=lambda v: v is None)
    last: int | None = Field(default=None, ge=1, exclude_if=lambda v: v is None)


class Generation(LessonRequest, ArtworkAndSpeech):
    study: StudySelection | None = Field(default=None, exclude_if=lambda v: v is None)
    language: Language = DEFAULT_LANGUAGE

    def planner_request(self):
        return LessonRequest(
            topic=self.topic,
            seconds=self.seconds,
            pace=self.pace,
            language=self.language,
            notes=self.notes,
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
