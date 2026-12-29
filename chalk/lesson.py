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
from .models import Model

type Duration = Literal[30, 60, 90, 120, 180, 240, 300]
type Pace = Literal["slow", "normal", "brisk"]
type StudyMode = Literal["overview", "teach", "revision", "deep"]
ConceptId = Annotated[str, StringConstraints(pattern=r"^c[1-9][0-9]*$")]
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


class Evidence(Contract):
    page: int = Field(ge=1)
    quote: str = Field(min_length=1, max_length=320)


class StudyConcept(Contract):
    id: ConceptId
    title: str = Field(min_length=1, max_length=160)
    summary: str = Field(min_length=1, max_length=520)
    evidence: list[Evidence] = Field(min_length=1, max_length=3)


class StudyMaterial(Contract):
    mode: StudyMode
    concepts: list[StudyConcept] = Field(min_length=1, max_length=28)

    @model_validator(mode="after")
    def unique_concepts(self) -> Self:
        if len({c.id for c in self.concepts}) != len(self.concepts):
            raise ValueError("Duplicate study concept ID")
        return self


class LessonRequest(Contract):
    topic: str = Field(min_length=1, max_length=2000)
    seconds: Duration = 180
    pace: Pace = "normal"
    # Preserve the exact request bytes of previously saved English runs.
    language: Language = Field(default=DEFAULT_LANGUAGE, exclude_if=lambda v: v == DEFAULT_LANGUAGE)

    # Older paid plans were authored by Sarvam 105B without this field.
    model: Model | None = Field(default=None, exclude_if=lambda v: v is None)
    notes: StudyMaterial | None = Field(default=None, exclude_if=lambda v: v is None)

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
        # some languages need more time. Never speed up an encoded lesson.
        tenths = {"slow": 9, "normal": 10, "brisk": 11}[self.pace]
        rate = LANGUAGES[self.language].words_per_minute
        return (self.seconds * rate * tenths + 300) // 600


class Arc(Contract):
    learner_level: str = Field(min_length=1, max_length=100)
    # Bound the response at the transport. A worked example may need a complete
    # trace, and character counts do not measure the spoken length across scripts.
    aha_sentence: str = Field(min_length=1)
    core_misconception: str
    running_example: str = Field(min_length=1)
    analogy_map: str


class Heading(Contract):
    alignment: Literal["left", "center", "right"]
    user_quote: str = Field(max_length=2000)


class Scene(Contract):
    id: str = Field(pattern=r"^s[0-9]{2}$")
    title: str = Field(min_length=1, max_length=75)
    micro_idea: str = Field(min_length=3)
    opens_on: str
    handoff_question: str
    visual_topology: str = Field(min_length=3)
    story_role: Role
    target_words: int = Field(ge=10, le=600)
    claims_risk: Literal["low", "high"]
    # One continuous script authored across the whole lesson. Historical
    # plans have no spoken steps and remain byte-identical when saved.
    spoken_steps: list[Annotated[str, StringConstraints(min_length=1)]] = Field(
        default_factory=list, max_length=8, exclude_if=lambda v: not v
    )
    source_ids: list[ConceptId] = Field(
        default_factory=list, min_length=1, max_length=28, exclude_if=lambda v: not v
    )


class LessonPlan(Contract):
    title: str = Field(min_length=1, max_length=100)
    lesson_arc: Arc
    hook_object: str = Field(min_length=3)
    visual_conventions: list[Annotated[str, StringConstraints(min_length=1)]] = Field(min_length=1)
    heading_placement: Heading
    scenes: list[Scene] = Field(min_length=2, max_length=14)

    @model_validator(mode="after")
    def check_sequence(self) -> Self:
        if any(scene.id != f"s{i:02d}" for i, scene in enumerate(self.scenes, start=1)):
            raise ValueError("Expected sequential scene IDs")
        return self
