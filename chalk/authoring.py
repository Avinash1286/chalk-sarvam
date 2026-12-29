"""Server-only credential selection and receipt handling for lesson authoring."""

import json

from .models import CEREBRAS_ENDPOINT, Model, provider
from .sarvam import ReplyError, _object


def author_key(model: Model | None, sarvam_key: str, cerebras_key: str) -> str:
    return cerebras_key if provider(model) == "cerebras" else sarvam_key


def auth_headers(url: str, key: str) -> dict[str, str]:
    # Callers must first select a fixed, allowed endpoint.
    if url == CEREBRAS_ENDPOINT:
        return {"authorization": f"Bearer {key}"}
    return {"api-subscription-key": key}


def cerebras_reply(raw: bytes, model: str, *, streaming: bool) -> bytes:
    """Keep the final answer and usage, excluding separate private reasoning fields."""

    def clean(data: bytes) -> bytes:
        packet = _object(data.decode())
        if packet.get("model", model) != model:
            raise ReplyError("model_mismatch")
        changed = False
        for item in [packet, *packet.get("choices", [])]:
            for part in [item, item.get("message"), item.get("delta")]:
                if isinstance(part, dict):
                    for name in ("reasoning", "reasoning_content", "reasoning_details"):
                        if name in part:
                            del part[name]
                            changed = True
        return json.dumps(packet, ensure_ascii=False).encode() if changed else data

    try:
        if not streaming:
            return clean(raw)
        lines = []
        for line in raw.splitlines(keepends=True):
            if line.startswith(b"data:"):
                data = line[5:].strip()
                if data and data != b"[DONE]":
                    line = line.replace(data, clean(data), 1)
            lines.append(line)
        return b"".join(lines)
    except (ValueError, AttributeError, TypeError, RecursionError):
        raise ReplyError("invalid_response") from None
