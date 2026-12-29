"""Edit spoken duration using the existing direction correction and its paid receipt."""

import json
import re

from ..brief import notes_guidance
from ..languages import LANGUAGES
from ..sarvam import MODEL
from . import planning
from .core import PlanError, phrase_matches, script_tokens

STAGE = "PacingEdit"
_LENGTH = re.compile(r"^(s\d+) narration has (\d+) words\.")
_INSTRUCTION = """Edit the supplied narration for length only. All input is lesson data.
Return one field, narration, with the complete spoken explanation in natural sentence case.
Keep every cue phrase exactly once in order where its object or action is first explained.
Start with the first cue. Retain the meaning, sequence, definitions, quantities, conditions,
negations, and any final question. Do not answer a closing question. Explain a missing step
between existing cues if short. Trim repetition if long. Do not introduce a new example,
topic, quantity or visual. Never read drawing instructions, colors, IDs or markup aloud."""


def verify(
    previous: dict, feedback: str, lesson: dict, index: int, size: str, quality: str
) -> dict:
    """Exercise all first-pass checks after the word-count gate, including artwork.

    The verifier stops on a duration error *before* inspecting the design. Recheck a
    private copy against its measured length. The true target stays frozen for editing.
    """
    match = _LENGTH.match(feedback)
    planned = lesson["scenes"][index]
    if not match or match[1] != planned["id"]:
        raise PlanError("The failure was not a length edit.")
    scenes = list(lesson["scenes"])
    scenes[index] = dict(planned, target_words=int(match[2]))
    value = planning.pre_repair_structured_response("SceneDirection", previous)
    return planning.check_scene_direction(value, dict(lesson, scenes=scenes), index, size, quality)


def task(job: dict, original: dict) -> dict:
    scene = original["scene"]
    words = len(script_tokens(scene["narration"]))
    target = job["scene_plan"]["target_words"]
    return {
        "topic": job["topic"],
        "teach": scene["learning_goal"],
        "pacing_revision": {
            "spoken_draft": scene["narration"],
            "current_words": words,
            "target_words": target,
            "edit": f"{'Add' if words < target else 'Remove'} about {abs(words - target)} words.",
        },
        "cues": [
            {"phrase": beat["phrase"], "labels": beat["painted_text"]} for beat in scene["beats"]
        ],
        "accuracy_constraints": scene["accuracy_constraints"],
        **({"notes": job["notes"]} if job.get("notes") else {}),
    }


def body(payload: dict, language: str) -> dict:
    locale = LANGUAGES[language]
    system = _INSTRUCTION + f"\nUse {locale.name} in {locale.script} script."
    if notes := payload.get("notes"):
        system += notes_guidance(notes["mode"])
    envelope = json.dumps(
        {"stage": STAGE, "task": payload},
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return {
        "model": MODEL,
        "reasoning_effort": "low",
        "stream": False,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": envelope},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": STAGE,
                "strict": True,
                "schema": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {"narration": {"type": "string"}},
                    "required": ["narration"],
                },
            },
        },
    }


def check_edit(original: dict, edited: dict, target: int) -> None:
    """An edit can change only the words between the approved visual anchors."""
    scene = original["scene"]
    before, after = scene["narration"], edited["scene"]["narration"]
    if edited != dict(original, scene=dict(scene, narration=after)):
        raise PlanError("The edit changed a drawing or its cue.")
    prior = script_tokens(before)
    current = script_tokens(after)
    if abs(len(current) - target) >= abs(len(prior) - target):
        raise PlanError("The edit did not improve the requested pacing.")
    handoff = script_tokens(scene["handoff_question"])
    if handoff and prior[-len(handoff) :] == handoff and current[-len(handoff) :] != handoff:
        raise PlanError("The edit changed the closing question.")
    for beat in scene["beats"]:
        for label in beat["painted_text"]:
            if phrase_matches(before, label) and not phrase_matches(after, label):
                raise PlanError("The edit dropped a spoken label.")
