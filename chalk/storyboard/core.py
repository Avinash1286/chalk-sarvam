import hashlib
import json
import re
import unicodedata
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

HEADING_CENTER_TOLERANCE = 0.02


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Box(StrictModel):
    x: float = Field(ge=0, le=1000)
    y: float = Field(ge=0, le=1000)
    width: float = Field(gt=0, le=1000)
    height: float = Field(gt=0, le=1000)


class Region(StrictModel):
    id: str
    kind: Literal["text", "graphic"]
    boxes: list[Box] = Field(max_length=12)
    polygons: list[list[Annotated[float, Field(ge=0, le=1000)]]] = Field(max_length=12)
    pixel_mode: Literal["all", "dark"]
    observed_text: str
    description: str = Field(min_length=1, max_length=700)

    @field_validator("polygons")
    @classmethod
    def nonempty_paths(cls, paths):
        # Some vision answers encode no polygon as [[]] alongside a valid
        # box. Empty paths contribute no pixels. Keep every nonempty path
        # for the renderer's normal bounds, vertex and ownership checks.
        return [path for path in paths if path]


class Annotation(StrictModel):
    artwork_ok: bool
    artwork_issues: list[str] = Field(max_length=12)
    regions: list[Region] = Field(min_length=3, max_length=24)


class CuedAnnotation(Annotation):
    model_config = ConfigDict(title="Annotation")
    regions: list[Region] = Field(min_length=2, max_length=24)


SAMPLE_RATE = 24000


class PlanError(ValueError):
    """An authored plan cannot be rendered without guessing its intent."""


# Indic vowel signs and viramas are combining marks. Keep them with the
# adjacent letters so word budgets and phrase spans use the same indices.
_MARKS = "".join(
    chr(code)
    for code in (*range(0x0300, 0x0370), *range(0x0900, 0x0D80))
    if unicodedata.category(chr(code)).startswith("M")
)
_WORD = rf"[^\W_](?:[^\W_]|[{_MARKS}\u200c\u200d])*"
SCRIPT_WORD = re.compile(rf"{_WORD}(?:'{_WORD})*")


def script_tokens(text: str) -> list[str]:
    """Match words case-insensitively; punctuation is not a timing anchor."""
    return SCRIPT_WORD.findall(unicodedata.normalize("NFC", text).lower().replace("\u2019", "'"))


def _error(condition: bool, message: str) -> None:
    if not condition:
        raise PlanError(message)


def phrase_matches(text: str, phrase: str) -> list[tuple[int, int]]:
    words, wanted = script_tokens(text), script_tokens(phrase)
    if not wanted:
        return []
    return [
        (i, i + len(wanted))
        for i in range(len(words) - len(wanted) + 1)
        if words[i : i + len(wanted)] == wanted
    ]


def anchor_token_span(text: str, anchor: dict, where: str = "anchor") -> tuple[int, int]:
    matches = phrase_matches(text, anchor.get("phrase", ""))
    _error(bool(matches), f"{where}: phrase {anchor.get('phrase')!r} is absent from script")
    _error(
        "occurrence" in anchor or len(matches) == 1,
        f"{where}: ambiguous phrase; set occurrence (1..{len(matches)})",
    )
    occurrence = anchor.get("occurrence", 1)
    _error(
        isinstance(occurrence, int)
        and not isinstance(occurrence, bool)
        and 1 <= occurrence <= len(matches),
        f"{where}: occurrence must identify one of {len(matches)} matches",
    )
    return matches[occurrence - 1]


def json_hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def utterances(scene: dict, max_words: int = 38) -> list[dict]:
    """Break long narration at natural word boundaries while keeping every cue phrase intact."""

    text = scene["narration"]
    word_groups = list(re.finditer(r"\S+", text))
    protected = set()
    for beat in scene["beats"]:
        matches = phrase_matches(text, beat["phrase"])
        if len(matches) != 1:
            raise PlanError(f"{scene['id']}: narration anchors must identify one phrase")
        first, end = matches[0]
        protected.update(range(first + 1, end))
    chunks, start, offset = [], 0, 0
    boundaries = []
    for index, group in enumerate(word_groups, 1):
        offset += len(script_tokens(group.group()))
        if offset not in protected:
            boundaries.append(index)
        if index - start < max_words and index != len(word_groups):
            continue
        available = [item for item in boundaries if item > start]
        if not available:
            continue
        if index == len(word_groups):
            split = index
        else:
            natural = [
                item
                for item in available
                if item - start >= 10
                and re.search(r"[.!?;:,।॥][\"'”’)]*$", word_groups[item - 1].group())
            ]
            split = (natural or available)[-1]
        chunks.append(text[word_groups[start].start() : word_groups[split - 1].end()])
        start = split
    if not chunks or start != len(word_groups):
        raise PlanError(f"{scene['id']}: could not segment narration and preserve its cue phrases")
    return [
        {"id": f"u{index:02}", "text": chunk, "speed": 1.0, "pause_after": 0.0}
        for index, chunk in enumerate(chunks, 1)
    ]
