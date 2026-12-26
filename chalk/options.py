"""Settings shared by the HTTP gateway and voice and illustration workers."""

from typing import Literal, get_args

from pydantic import Field, field_validator

from .lesson import Contract, Duration, LessonRequest, Pace
from .speech import DEFAULT_VOICE

VOICES = {
    DEFAULT_VOICE: "Aparna · Tutor",
    "dev_en_conversational": "Dev · Conversational",
    "sanchita_en_companion": "Sanchita · Companion",
    "sunny_en_social": "Sunny · Social",
}
type Quality = Literal["high", "medium"]


class ArtworkAndSpeech(Contract):
    quality: Quality = "high"
    voice: str = DEFAULT_VOICE

    @field_validator("voice")
    @classmethod
    def available(cls, voice):
        if voice not in VOICES:
            raise ValueError("Choose a listed Bulbul voice.")
        return voice


class Generation(LessonRequest, ArtworkAndSpeech):
    def planner_request(self):
        return LessonRequest(topic=self.topic, seconds=self.seconds, pace=self.pace)


class Preferences(ArtworkAndSpeech):
    seconds: Duration = 60
    pace: Pace = "normal"
    revision: int = Field(default=0, ge=0)


def catalog(enabled: bool):
    return {
        "generation_enabled": enabled,
        "voices": [{"id": key, "name": name} for key, name in VOICES.items()],
        "qualities": get_args(Quality.__value__),
        "paces": get_args(Pace.__value__),
        "durations": get_args(Duration.__value__),
    }
