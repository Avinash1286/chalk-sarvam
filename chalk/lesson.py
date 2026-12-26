"""The contract between the lesson planner and independent scene directors."""

import math
import unicodedata
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from .languages import DEFAULT_LANGUAGE, LANGUAGES, Language

type Duration = Literal[30, 60, 90, 120, 180, 240, 300]
type Pace = Literal["slow", "normal", "brisk"]
type Role = Literal[
    "hook",
    "analogy",
    "mechanism",
    "worked_example",
    "correction",
    "problem",
    "fix",
    "comparison",
    "result",
    "recap",
    "limits",
    "",
]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class LessonRequest(Contract):
    topic: str = Field(min_length=8, max_length=2000)
    seconds: Duration = 180
    pace: Pace = "normal"
    # Preserve the exact request bytes of previously saved English runs.
    language: Language = Field(default=DEFAULT_LANGUAGE, exclude_if=lambda v: v == DEFAULT_LANGUAGE)

    @field_validator("topic", mode="before")
    @classmethod
    def clean_topic(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("Expected a text topic")
        topic = unicodedata.normalize("NFC", value.strip())
        if any(unicodedata.category(ch) in {"Cc", "Cs"} and ch not in "\n\r\t" for ch in topic):
            raise ValueError("Unsupported character in topic")
        return topic

    @property
    def scene_count(self) -> int:
        return min(14, max(2, math.ceil(self.seconds / 20)))

    @property
    def target_words(self) -> int:
        # Match the budget to natural speech before planning. Longer words in
        # Tamil and Telugu need more time. Never speed up an encoded lesson.
        tenths = {"slow": 9, "normal": 10, "brisk": 11}[self.pace]
        rate = LANGUAGES[self.language].words_per_minute
        return (self.seconds * rate * tenths + 300) // 600


class Arc(Contract):
    learner_level: str = Field(min_length=1, max_length=100)
    aha_sentence: str = Field(min_length=1, max_length=600)
    core_misconception: str = Field(max_length=600)
    running_example: str = Field(min_length=1, max_length=600)
    analogy_map: str = Field(max_length=600)


class Heading(Contract):
    alignment: Literal["left", "center", "right"]
    user_quote: str = Field(max_length=2000)


class Scene(Contract):
    id: str = Field(pattern=r"^s[0-9]{2}$")
    title: str = Field(min_length=1, max_length=75)
    micro_idea: str = Field(min_length=3, max_length=600)
    opens_on: str = Field(max_length=600)
    handoff_question: str = Field(max_length=600)
    # Connected diagrams can require several sentences. Keep the complete layout.
    visual_topology: str = Field(min_length=3, max_length=1200)
    story_role: Role
    target_words: int = Field(ge=10, le=600)
    claims_risk: Literal["low", "high"]


class LessonPlan(Contract):
    title: str = Field(min_length=1, max_length=100)
    lesson_arc: Arc
    hook_object: str = Field(min_length=3, max_length=600)
    visual_conventions: list[Annotated[str, StringConstraints(min_length=5, max_length=800)]] = (
        Field(min_length=1, max_length=10)
    )
    heading_placement: Heading
    scenes: list[Scene] = Field(min_length=2, max_length=14)

    @model_validator(mode="after")
    def check_sequence(self) -> Self:
        if any(scene.id != f"s{i:02d}" for i, scene in enumerate(self.scenes, start=1)):
            raise ValueError("Expected sequential scene IDs")
        return self
