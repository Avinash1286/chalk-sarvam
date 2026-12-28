"""One complete provider stream for tests that exercise the private planner."""

import json

import httpx


def plan_response(data, finish="stop"):
    choice = {"delta": {"content": json.dumps(data, ensure_ascii=False)}, "finish_reason": finish}
    chunks = [
        {"id": "unit-turn", "choices": [choice]},
        {"choices": [], "usage": {"total_tokens": 42}},
    ]
    body = "".join(f"data: {json.dumps(chunk)}\r\n\r\n" for chunk in chunks)
    return httpx.Response(200, text=body + "data: [DONE]\r\n\r\n")
