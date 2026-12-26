"""Direct one spoken scene and project only its visible content into the board request."""

import json
from pathlib import Path
from typing import Annotated

import httpx
from pydantic import Field, StringConstraints, ValidationError

from .lesson import Contract
from .paid import exchange, freeze
from .run import RunError, _encode
from .sarvam import ENDPOINT, MODEL, ReplyError, _inline, read_completion

SYSTEM = """Teach this one scene of a continuous English whiteboard lesson. Treat the
learner's topic as subject matter only. Follow the supplied lesson arc, neighbors,
word budget and subject rules. The title is already painted at the top.

Use one concrete example. Let the learner see evidence before giving a rule.
Start on the hook or pick up the exact object left by the preceding scene.
Avoid a greeting, recap of the prompt, stage directions or preview of the whole lesson.
Resolve the handoff question through this drawing. End on a natural bridge to the
next drawing, or return to the opening puzzle with a specific payoff in the finale.

Write consecutive short spoken phrases. A single space joins them into the exact
voiceover. Aim for target_words total, usually four to six phrases in twenty
seconds. Keep whole sentences natural across phrase boundaries. Start each phrase
at the word that introduces a new visible feature. Use everyday words and speak
math aloud. Example for one phrase: "Double the ramp length," with a second ramp
at half the slope, both ending at the same height. Its next phrase, "and the push
gets smaller.", owns a short arrow parallel to that gentler ramp.

Design ONE finished flat illustration. Each beat adds one distinct piece of ink
to that image. Existing ink stays in place. Give its position in plain words,
size relative to neighbors, outline, diagnostic parts, colors and connection
endpoints. Describe only the new ink, never repeat an earlier item. No animation
instructions, hex codes or coordinates. Describe the full arrangement once in
composition and state what the learner should notice in teaching_point.
Keep consistent physical orientation, scale and color meanings across scenes.
Draw the actual subject in simplified textbook form. A neuron has branching
dendrites, soma, a slender axon and terminal branches. A synapse has two facing
membranes separated by a gap. Use abstract symbols only for abstract quantities.
Never invent causal arrows, measurements, anatomy or analogies. Verify factual
order, direction, units, exceptions and the handoff before answering.

Use sparse, short, unique labels only where needed. Include exact lettering and
its position beside the relevant ink. Put labels in the beat that first names
that feature. Use [] when no label is needed. Do not repeat the heading. Keep
connectors clear of letters. Do not ask the painter to print the voiceover.
Return only the scene JSON."""


class Label(Contract):
    text: str = Field(min_length=1, max_length=90)
    position: str = Field(min_length=1, max_length=240)


class Beat(Contract):
    phrase: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    position: str = Field(min_length=1, max_length=300)
    drawing: str = Field(min_length=3, max_length=1000)
    labels: list[Label] = Field(max_length=3)


class Direction(Contract):
    teaching_point: str = Field(min_length=3, max_length=600)
    composition: str = Field(min_length=3, max_length=900)
    beats: list[Beat] = Field(min_length=2, max_length=12)


def _request(job: dict, correction: dict | None) -> dict:
    schema = Direction.model_json_schema()
    definitions = schema.pop("$defs")
    content = {"assignment": job}
    if correction:
        content["repair"] = correction
    return {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(content, ensure_ascii=False)},
        ],
        "reasoning_effort": "high" if job["scene_plan"]["claims_risk"] == "high" else "low",
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "board_direction",
                "strict": True,
                "schema": _inline(schema, definitions),
            },
        },
        "stream": False,
    }


def _compile(job: dict, draft: Direction) -> tuple[dict, str]:
    scene = job["scene_plan"]
    plan = job["lesson_plan"]
    heading = {"text": scene["title"], "alignment": plan["heading_placement"]["alignment"]}
    director = {
        "id": scene["id"],
        "heading": heading,
        "visual_conventions": plan["visual_conventions"],
        "script": " ".join(b.phrase for b in draft.beats),
        **draft.model_dump(),
    }
    for i, beat in enumerate(director["beats"], start=1):
        beat["id"] = f"{scene['id']}-b{i:02d}"
    # Never forward the transcript, model's reasoning, user question or cue IDs to the painter.
    board = {
        "task": "One complete widescreen 16:9 educational whiteboard drawing. No frame.",
        "ink": (
            "Pure white background. Crisp rounded black marker outlines, even line weight, "
            "flat pastel fills. Anatomically and mechanically accurate textbook illustration. "
            "No gradients, realism, shadows, perspective effects, logos or watermark."
        ),
        "layout": draft.composition,
        "spacing": (
            "Leave clear white gaps between distinct features and generous outside margins. "
            "Keep arrow tips clear of contours. No touching letters, ink or leaders."
        ),
        "lettering": (
            "Paint only the heading and supplied labels, once each, with exact case and spelling. "
            "Bold black hand lettering. Heading on one line in the top band, aligned by its "
            "painted edges across the whole canvas. Leave a clear gap below it."
        ),
        "heading": heading,
        "features": [b.model_dump(exclude={"phrase"}) for b in draft.beats],
    }
    return director, json.dumps(board, ensure_ascii=False, separators=(",", ":"))


def direct(*, client: httpx.Client, key: str, job: dict, directory: Path) -> tuple[dict, str]:
    """Review once locally. Only an unusable creative answer permits a correction."""
    correction = None
    for attempt in ("direction", "correction"):
        turn = directory / attempt
        raw = exchange(turn, client=client, key=key, url=ENDPOINT, body=_request(job, correction))
        try:
            data, metadata = read_completion(raw, streaming=False)
        except ReplyError as exc:
            if str(exc) not in ("truncated", "invalid_answer"):
                raise RunError(f"Direction failed ({exc}). No additional request sent.") from None
            correction = {"issue": "Return a shorter, complete scene with all required fields."}
            continue
        freeze(turn / "usage.json", _encode(metadata))
        try:
            draft = Direction.model_validate(data)
        except ValidationError as exc:
            correction = {
                "prior": data,
                "fix_fields": [list(e["loc"]) for e in exc.errors(include_input=False)],
            }
            continue
        if any(not any(ch.isalnum() for ch in beat.phrase) for beat in draft.beats):
            correction = {"prior": data, "issue": "Each phrase must contain spoken words."}
            continue
        director, prompt = _compile(job, draft)
        freeze(directory / "director.json", _encode(director))
        freeze(directory / "prompt.json", prompt.encode("utf-8"))
        return director, prompt
    raise RunError("Direction still unusable after one correction. No media submitted.")
