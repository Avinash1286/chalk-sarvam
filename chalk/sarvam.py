"""Wire contract for a Sarvam 105B planning turn. Never execute partial content."""

import json
from typing import Any

from .brief import SYSTEM, lesson_brief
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
    # Scene identity belongs to the application. The model supplies only creative decisions.
    scene = schema["$defs"]["Scene"]
    del scene["properties"]["id"]
    scene["required"].remove("id")
    schema["properties"]["scenes"].update(
        minItems=request.scene_count, maxItems=request.scene_count
    )
    definitions = schema.pop("$defs")
    schema = _inline(schema, definitions)
    body = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(lesson_brief(request), ensure_ascii=False)},
        ],
        "reasoning_effort": "low",
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "lesson_plan", "strict": True, "schema": schema},
        },
        "stream": request.scene_count >= 4,
    }
    if body["stream"]:
        body["stream_options"] = {"include_usage": True}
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


def read_reply(raw: bytes, request: LessonRequest, *, streaming: bool) -> tuple[LessonPlan, dict]:
    parsed, receipt = read_completion(raw, streaming=streaming)
    try:
        return normalize_plan(parsed, request), receipt
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        raise ReplyError("invalid_plan") from None
