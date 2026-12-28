"""Wire contract for a Sarvam 105B planning turn. Never execute partial content."""

import json
import re
from typing import Any

from pydantic import ValidationError
from pydantic_core import from_json

from .brief import SYNAPSE_RELEASE, diagram_guidance, lesson_brief, planner_system, visual_key
from .lesson import LessonPlan, LessonRequest
from .planning import normalize_plan

ENDPOINT = "https://api.sarvam.ai/v2/chat/completions"
MODEL = "sarvam-105b"


class ReplyError(Exception):
    """A stable error code safe to report without exposing the learner's topic."""


def _inline(node: dict, definitions: dict) -> dict:
    """Inline the acyclic plan types for providers that accept only self-contained schemas."""
    if "$ref" in node:
        return _inline(definitions[node["$ref"].split("/")[-1]], definitions)
    # Hard boundaries in constrained decoding can force a quote mid-sentence.
    # Ask for compact thoughts and enforce the storage bounds only after generation.
    result = {k: v for k, v in node.items() if k not in {"title", "maxLength"}}
    if "properties" in node:
        result["properties"] = {
            name: _inline(value, definitions) for name, value in node["properties"].items()
        }
    if "items" in node:
        result["items"] = _inline(node["items"], definitions)
    return result


def request_body(request: LessonRequest) -> dict:
    schema = LessonPlan.model_json_schema()
    # A level is a classification, never another paragraph of the lesson.
    schema["$defs"]["Arc"]["properties"]["learner_level"] = {
        "type": "string",
        "enum": ["beginner", "intermediate", "advanced"],
    }
    # Scene identity belongs to the application. The model supplies only creative decisions.
    scene = schema["$defs"]["Scene"]
    del scene["properties"]["id"]
    scene["required"].remove("id")
    if request.notes:
        scene["required"].append("source_ids")
        scene["properties"]["source_ids"]["maxItems"] = len(request.notes.concepts)
        scene["properties"]["source_ids"]["items"] = {
            "type": "string",
            "enum": [c.id for c in request.notes.concepts],
        }
    else:
        # A plain prompt must still reconstruct the exact pre-notes receipt.
        del scene["properties"]["source_ids"]
    schema["properties"]["scenes"].update(
        minItems=request.scene_count, maxItems=request.scene_count
    )
    definitions = schema.pop("$defs")
    schema = _inline(schema, definitions)
    instructions = planner_system(request)
    if re.search(
        r"\b(forces?|tension|torque|pulleys?|friction|levers?|mechanics)\b", request.topic, re.I
    ):
        instructions += (
            "\nDistinguish motion from force. Identify who acts on which object, "
            "and attach the force arrow to that object."
        )
    if not request.notes and (
        reference := diagram_guidance(request.topic, language=request.language)
    ):
        instructions += "\n" + reference
    colors = visual_key(request.topic)
    if colors and not request.notes:
        instructions += (
            "\nFocus on a single chemical synapse between two neurons in the brain. Both "
            "cells are neurons throughout. Exclude muscles and peripheral reflex arcs. "
            "Progress from the whole sending neuron "
            "to a magnified terminal, then to the receiving cell. Dendrites receive inputs. "
            "Follow an action potential from the start of the axon to a terminal. Stop there. "
            "Show calcium entry and release only in the close-up. Finish with how the "
            "receiving cell combines inputs. Threshold is a voltage, never draw it as an "
            "anatomical structure. Give the learner a puzzle about the gap. "
            "Receptors bind neurotransmitters. It is the receiving neuron that integrates "
            "many inputs. Use short noun phrases for headings. Avoid all drawing "
            "instructions in micro_idea. Use this palette for visible parts only. "
            + json.dumps(colors)
            + "\nUse these facts to check the order of events. "
            + SYNAPSE_RELEASE
        )
    instructions += (
        "\nAvoid repetitions. Keep strings concise. Begin directly with the JSON object. "
        "Stop after the final closing brace."
    )
    body = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": instructions},
            {
                "role": "user",
                "content": json.dumps(lesson_brief(request), ensure_ascii=False, indent=2),
            },
        ],
        "reasoning_effort": "low",
        "temperature": 0.65,
        "frequency_penalty": 0.025,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "lesson_plan", "strict": True, "schema": schema},
        },
        # Receive provider progress even on short plans. Only a complete,
        # valid plan with a stop event can start paid scene work.
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    return body


def _unique(pairs: list[tuple[str, Any]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate field")
    return result


def _bad_constant(value: str) -> None:
    raise ValueError("Non-finite number")


def _object(raw: str) -> dict:
    value = json.loads(raw, object_pairs_hook=_unique, parse_constant=_bad_constant)
    if not isinstance(value, dict):
        raise ValueError("Expected JSON object")
    return value


class PlanProgress:
    """Stop a runaway stream once it cannot fit the existing plan contract.

    Only inspect complete SSE lines and only the assistant's answer. Incomplete
    JSON, missing fields and split UTF-8 characters are normal while streaming.
    The complete response still goes through read_reply before anything runs.
    """

    def __init__(self):
        self.pending = bytearray()
        self.answer = []
        self.new_chars = 0

    def feed(self, chunk: bytes) -> None:
        self.pending.extend(chunk)
        if b"\n" not in chunk:
            return
        *lines, self.pending = self.pending.split(b"\n")
        for line in lines:
            if not line.startswith(b"data:"):
                continue
            event = line[5:].strip()
            if not event or event == b"[DONE]":
                continue
            try:
                packet = json.loads(event)
                for choice in packet["choices"]:
                    content = choice["delta"].get("content")
                    if isinstance(content, str):
                        self.answer.append(content)
                        self.new_chars += len(content)
            except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
                # A full parse at the end determines the original error.
                continue
        # Amortize validation over many network chunks. This is a sampling
        # interval, not a limit on the answer or on the provider's tokens.
        if self.new_chars < 512:
            return
        self.new_chars = 0
        try:
            plan = from_json("".join(self.answer), allow_partial="trailing-strings")
            LessonPlan.model_validate(plan)
        except ValidationError as exc:
            if any(
                issue["type"] in ("string_too_long", "too_long")
                for issue in exc.errors(include_input=False, include_url=False)
            ):
                raise ReplyError("invalid_plan") from None
        except (ValueError, RecursionError):
            pass


def _events(text: str):
    for line in text.split("\n"):
        if not line.startswith("data:"):
            continue
        packet = line[5:].strip()
        if packet == "[DONE]":
            return
        if packet:
            yield _object(packet)
    raise ReplyError("incomplete_stream")


def read_completion(raw: bytes, *, streaming: bool) -> tuple[dict, dict]:
    """Decode a private HTTP response after receipt, including the final usage-only SSE chunk."""
    try:
        text = raw.decode("utf-8")
        parts = []
        reason = None
        receipt = {}
        packets = _events(text) if streaming else [_object(text)]
        for packet in packets:
            if "error" in packet:
                raise ReplyError("provider_error")
            if packet.get("id"):
                receipt["id"] = packet["id"]
            if packet.get("usage") is not None:
                receipt["usage"] = packet["usage"]
            choices = packet["choices"]
            if not choices and streaming and "usage" in packet:
                continue
            if len(choices) != 1 or reason is not None:
                raise ReplyError("invalid_choices")
            choice = choices[0]
            if choice.get("index", 0) != 0:
                raise ReplyError("invalid_choices")
            reason = choice.get("finish_reason")
            if reason == "length":
                raise ReplyError("truncated")
            if reason not in (None, "stop"):
                raise ReplyError("generation_stopped")
            # Only final answer tokens belong in the plan, never reasoning deltas.
            content = choice["delta" if streaming else "message"].get("content")
            if content is not None:
                parts.append(content)
        if reason != "stop":
            raise ReplyError("missing_stop")
        content = "".join(parts)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        raise ReplyError("invalid_response") from None
    if not content.strip():
        raise ReplyError("empty_answer")
    try:
        return _object(content), receipt
    except (ValueError, RecursionError):
        raise ReplyError("invalid_answer") from None


def read_reply(
    raw: bytes, request: LessonRequest, *, streaming: bool, prior: bool = False
) -> tuple[LessonPlan, dict]:
    parsed, receipt = read_completion(raw, streaming=streaming)
    try:
        return normalize_plan(parsed, request, prior=prior), receipt
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        raise ReplyError("invalid_plan") from None
