"""Private lesson authoring catalog. Provider IDs stay distinct in saved lessons."""

from typing import Literal, get_args

SARVAM_ENDPOINT = "https://api.sarvam.ai/v2/chat/completions"
CEREBRAS_ENDPOINT = "https://api.cerebras.ai/v1/chat/completions"

type CerebrasModel = Literal["inkling-2-small", "qwen-3.8-27b", "gpt-oss-120b"]
CEREBRAS_MODELS = frozenset(get_args(CerebrasModel.__value__))

type Model = (
    Literal[
        "sarvam-105b",
        "sarvam-105b-conversations",
        "glm5.3",
        "glm5.3-flash",
        "gemma4",
        "deepseekv4.1-flash-1017",
        "deepseekv4.1-flash-1017-interactive",
        "deepseekv4.1-flash-1214",
        "qwen38-27b",
    ]
    | CerebrasModel
)
MODELS: dict[Model, str] = {
    "sarvam-105b": "Sarvam 105B",
    "sarvam-105b-conversations": "Sarvam 105B Conversations",
    "glm5.3": "GLM 5.3",
    "glm5.3-flash": "GLM 5.3 Flash",
    "gemma4": "Gemma 4",
    "deepseekv4.1-flash-1017": "DeepSeek V4.1 Flash 1017",
    "deepseekv4.1-flash-1017-interactive": "DeepSeek V4.1 Flash 1017 Interactive",
    "deepseekv4.1-flash-1214": "DeepSeek V4.1 Flash 1214",
    "qwen38-27b": "Qwen 3.8 27B",
    "inkling-2-small": "Inkling 2 Small",
    "qwen-3.8-27b": "Qwen 3.8 27B",
    "gpt-oss-120b": "GPT-OSS 120B",
}
DEFAULT_MODEL: Model = "inkling-2-small"


def provider(model: Model | None) -> Literal["sarvam", "cerebras"]:
    if model is not None and model not in MODELS:
        raise ValueError("Unsupported lesson model")
    return "cerebras" if model in CEREBRAS_MODELS else "sarvam"


def chat_endpoint(model: Model | None) -> str:
    return CEREBRAS_ENDPOINT if provider(model) == "cerebras" else SARVAM_ENDPOINT


def _cerebras_schema(node: dict) -> dict:
    """Keep count guidance when strict decoding cannot enforce the local constraints."""
    omit = {"minItems", "maxItems", "minLength", "maxLength", "format", "pattern"}
    result = {k: v for k, v in node.items() if k not in omit}
    for field in ("properties", "$defs"):
        if field in node:
            result[field] = {k: _cerebras_schema(v) for k, v in node[field].items()}
    if isinstance(node.get("items"), dict):
        result["items"] = _cerebras_schema(node["items"])
    for field in ("anyOf", "prefixItems"):
        if field in node:
            result[field] = [_cerebras_schema(v) for v in node[field]]
    if node.get("type") == "object":
        result["additionalProperties"] = False
    lo, hi = node.get("minItems"), node.get("maxItems")
    if lo is not None or hi is not None:
        if lo == hi:
            hint = f"Exactly {lo} items."
        else:
            hint = " ".join(
                part
                for part in (
                    f"At least {lo} items." if lo is not None else "",
                    f"At most {hi} items." if hi is not None else "",
                )
                if part
            )
        result["description"] = (node.get("description", "") + " " + hint).strip()
    return result


def apply_model(body: dict, model: Model | None, *, guided: bool = False) -> dict:
    """Preserve the selected author throughout a lesson, including corrections."""
    chosen = model if model is not None else "sarvam-105b"
    request = {**body, "model": chosen}
    if provider(chosen) == "cerebras":
        request.pop("stream_options", None)
        if chosen == "inkling-2-small":
            request["reasoning_effort"] = "high"
        fmt = request.get("response_format")
        if fmt and fmt.get("type") == "json_schema":
            spec = fmt["json_schema"]
            request["response_format"] = {
                **fmt,
                "json_schema": {**spec, "schema": _cerebras_schema(spec["schema"])},
            }
    elif guided and chosen == "deepseekv4.1-flash-1017-interactive":
        # Named spoken lines already supply the per-beat plan. A fresh
        # constrained creative turn does not need an additional long trace.
        # Preserve reasoning for factual review and changes to the script.
        request["reasoning_effort"] = "none"
    elif chosen == "sarvam-105b-conversations":
        request.pop("reasoning_effort", None)
    elif (
        chosen in {"glm5.3", "glm5.3-flash", "gemma4"}
        and request.get("reasoning_effort") == "medium"
    ):
        request["reasoning_effort"] = "low"
    return request
