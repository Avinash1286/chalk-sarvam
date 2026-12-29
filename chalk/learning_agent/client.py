"""Private Sarvam Managed Agents REST transport.

REST paths and payloads: https://docs.sarvam.ai/managed-agents/sdks/rest-api
Only Chalk's server may supply session identifiers or register function declarations.
"""

import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from uuid import NAMESPACE_URL, uuid5

import httpx

BASE = "https://chat.sarvamclaw.sarvam.ai"
MODEL = "deepseekv4.1-flash-1017"
Delta = Callable[[str], Awaitable[None]]


class AgentError(Exception):
    """The server may log the status and code without exposing conversations."""

    def __init__(self, status: int = 502, code: str = "AGENT_PROTOCOL"):
        self.status = status
        self.code = code
        super().__init__(f"Sarvam agent {code} ({status})")


@dataclass(frozen=True)
class AgentCall:
    request_id: str
    tool_call_id: str
    name: str
    arguments: dict


@dataclass
class AgentTurn:
    id: str
    status: str
    text: str = ""
    calls: list[AgentCall] = field(default_factory=list)
    usage: dict = field(default_factory=dict)


def _id(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,255}", value):
        raise AgentError()
    return value


def _message_id(session: str, key: str) -> str:
    # Match both the HTTP and the provider's message-level replay protection.
    return str(uuid5(NAMESPACE_URL, f"{BASE}/{session}/{key}"))


def _settings(functions: list[dict]) -> dict:
    # Sarvam enables every built-in on a new agent unless each is explicitly disabled.
    builtin = ("web_search", "sandbox", "code_mode", "todo", "schedules", "clarify", "subagents")
    return {
        "version": 1,
        "model": MODEL,
        "reasoning": "low",
        "require_end_user": True,
        "builtin_tools": dict.fromkeys(builtin, False),
        "functions": functions,
        "tool_policy": {
            "default": "deny",
            "rules": [{"match": _id(f["name"]), "action": "allow"} for f in functions],
        },
        "limits": {
            "max_turns": 4,
            "max_tool_calls_per_turn": 6,
            "max_tokens_per_turn": 24000 if functions else 8000,
        },
    }


def _validate_settings(data: dict) -> None:
    # The provider reserves platform control tools even with a default-deny policy.
    # Keep the deny rule for every ordinary tool. Never accept other warnings.
    for warning in data.get("warnings") or []:
        if (
            not isinstance(warning, dict)
            or warning.get("code") != "rule_matches_platform_tool"
            or warning.get("path") != "tool_policy.default"
        ):
            raise AgentError(502, "AGENT_SETTINGS_WARNING")


def _decode(data: bytes | str) -> dict:
    try:
        value = json.loads(data)
    except (ValueError, RecursionError):
        raise AgentError() from None
    if not isinstance(value, dict):
        raise AgentError()
    return value


def _check(response: httpx.Response) -> None:
    if response.is_success:
        return
    code = "AGENT_HTTP"
    try:
        body = _decode(response.content)
        candidate = body.get("code")
        if isinstance(candidate, str) and re.fullmatch(r"[A-Z_]{2,60}", candidate):
            code = candidate
    except AgentError:
        pass
    raise AgentError(response.status_code, code)


def _calls(actions: list[dict], request_id: str = "") -> list[AgentCall]:
    if not isinstance(actions, list):
        raise AgentError()
    calls = []
    for item in actions:
        if (
            not isinstance(item, dict)
            or item.get("type", "function_call") != "function_call"
            or not isinstance(item.get("arguments"), dict)
        ):
            raise AgentError(502, "UNSUPPORTED_ACTION")
        calls.append(
            AgentCall(
                _id(request_id or item.get("requestId")),
                _id(item.get("toolCallId")),
                _id(item.get("name")),
                item["arguments"],
            )
        )
    if not calls:
        raise AgentError(502, "UNSUPPORTED_ACTION")
    return calls


async def _events(response: httpx.Response, on_delta: Delta | None) -> AgentTurn:
    """Expose only answer text. Tool inputs, reasoning and errors stay off the UI."""
    turn = AgentTurn("", "in_progress")
    try:
        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            event = _decode(payload)
            kind = event.get("type")
            if kind == "start":
                turn.id = _id(event.get("messageId"))
            elif kind == "text-delta":
                delta = event.get("delta")
                if not isinstance(delta, str):
                    raise AgentError()
                turn.text += delta
                if on_delta is not None:
                    await on_delta(delta)
            elif kind == "data-function-call-request":
                data = event.get("data")
                if not isinstance(data, dict):
                    raise AgentError()
                turn.calls = _calls(data.get("calls", []), _id(data.get("requestId")))
                turn.status = "requires_action"
            elif kind in {"data-approval-request", "data-clarify-request", "data-auth-request"}:
                raise AgentError(502, "UNSUPPORTED_ACTION")
            elif kind == "finish":
                meta = event.get("messageMetadata") or {}
                if not isinstance(meta, dict):
                    raise AgentError()
                turn.usage = meta.get("usage") or {}
                if not isinstance(turn.usage, dict):
                    raise AgentError()
                if turn.status == "in_progress":
                    turn.status = "failed" if event.get("finishReason") == "error" else "completed"
                break
            elif kind in {"error", "data-stopped"}:
                turn.status = "failed" if kind == "error" else "stopped"
                break
            elif kind == "data-stream-interrupted":
                break
    except httpx.TransportError:
        # Once assigned a turn ID, the caller can poll the same turn without re-sending.
        if not turn.id:
            raise
    _id(turn.id)
    return turn


class AgentClient:
    def __init__(self, api_key: str, transport: httpx.AsyncBaseTransport | None = None):
        if not api_key:
            raise AgentError(503, "AGENT_NOT_CONFIGURED")
        self.http = httpx.AsyncClient(
            base_url=BASE,
            headers={"Authorization": f"Bearer {api_key}", "X-Panja-Origin": "managed_agents"},
            transport=transport,
            timeout=httpx.Timeout(60, connect=8),
            follow_redirects=False,
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.http.aclose()

    async def _request(self, method, path, body=None, key=None, *, on_delta=None):
        headers = {"Idempotency-Key": key} if key else {}
        try:
            async with self.http.stream(method, path, headers=headers, json=body) as response:
                if response.is_success and "text/event-stream" in response.headers.get(
                    "content-type", ""
                ):
                    if not (path == "/v1/responses" or path.endswith("/tool-results")):
                        raise AgentError()
                    return await _events(response, on_delta)
                data = await response.aread()
                _check(response)
                return _decode(data) if data else {}
        except httpx.HTTPError:
            raise AgentError(503, "AGENT_TRANSPORT") from None

    async def bootstrap(self, name: str, instructions: str, key: str, *, functions=None) -> str:
        body = {"name": name, "instructions": instructions, "settings": _settings(functions or [])}
        data = await self._request("POST", "/v2/agents", body, f"{key}-create")
        _validate_settings(data)
        agent = _id(data.get("id"))
        await self._deploy(agent, key)
        return agent

    async def revise(self, agent_id: str, instructions: str, key: str, *, functions=None) -> int:
        path = f"/v1/agents/{_id(agent_id)}"
        await self._request("PUT", f"{path}/instructions", {"data": instructions}, f"{key}-text")
        updated = await self._request(
            "PUT", f"{path}/settings", _settings(functions or []), f"{key}-settings"
        )
        _validate_settings(updated)
        return await self._deploy(agent_id, key)

    async def _deploy(self, agent_id: str, key: str) -> int:
        path = f"/v2/agents/{agent_id}"
        saved = await self._request(
            "POST", f"{path}/versions", {"note": "Chalk learning coach"}, f"{key}-version"
        )
        version = saved.get("version")
        if type(version) is not int or version < 1:
            raise AgentError()
        await self._request("POST", f"{path}/deploy", {"version": version}, f"{key}-deploy")
        return version

    async def create_session(self, agent_id: str, end_user_id: str, key: str) -> str:
        data = await self._request(
            "POST",
            "/v1/conversations",
            {"agentId": _id(agent_id), "endUserId": _id(end_user_id)},
            key,
        )
        return _id(data.get("id"))

    async def turn(
        self, session_id: str, text: str, key: str, *, on_delta: Delta | None = None
    ) -> AgentTurn:
        mid = _message_id(_id(session_id), key)
        body = {
            "id": session_id,
            "message": {"id": mid, "role": "user", "parts": [{"type": "text", "text": text}]},
            "stream": on_delta is not None,
        }
        result = await self._request("POST", "/v1/responses", body, mid, on_delta=on_delta)
        return _accepted(result, session_id)

    async def poll(self, session_id: str, turn_id: str) -> AgentTurn:
        path = f"/v1/conversations/{_id(session_id)}/responses/{_id(turn_id)}"
        state = await self._request("GET", f"{path}/status")
        if state.get("id") != turn_id or state.get("conversationId") != session_id:
            raise AgentError()
        turn = AgentTurn(turn_id, state.get("status"), usage=state.get("usage") or {})
        if turn.status == "requires_action":
            turn.calls = _calls(state.get("requiredActions") or [])
        elif turn.status == "completed":
            details = await self._request("GET", path)
            if details.get("responseId") != turn_id:
                raise AgentError()
            turn.usage = details.get("usage") or turn.usage
            try:
                turn.text = "".join(
                    part["text"]
                    for message in details["output"]
                    if message.get("role") == "assistant"
                    for part in message["parts"]
                    if part["type"] == "text"
                )
            except (KeyError, TypeError, AttributeError):
                raise AgentError() from None
        elif turn.status not in {"in_progress", "stopped", "failed"}:
            raise AgentError()
        if not isinstance(turn.usage, dict):
            raise AgentError()
        return turn

    async def results(
        self,
        session_id: str,
        turn_id: str,
        request_id: str,
        outputs: dict[str, str],
        *,
        on_delta: Delta | None = None,
    ) -> AgentTurn:
        path = f"/v1/conversations/{_id(session_id)}/tool-results"
        body = {
            "requestId": _id(request_id),
            "results": [
                {"toolCallId": _id(k), "output": v, "isError": False} for k, v in outputs.items()
            ],
            "stream": on_delta is not None,
        }
        result = await self._request("POST", path, body, request_id, on_delta=on_delta)
        return _accepted(result, session_id, previous=turn_id)

    async def cancel(self, session_id: str, turn_id: str = "") -> None:
        # Sarvam stops the active turn for a session. A key scopes repeats to that turn.
        path = f"/v1/conversations/{_id(session_id)}/stop"
        await self._request("POST", path, key=_message_id(session_id, f"stop:{turn_id}"))

    async def delete_session(self, session_id: str) -> None:
        try:
            await self._request(
                "DELETE",
                f"/v1/conversations/{_id(session_id)}",
                key=_message_id(session_id, "delete"),
            )
        except AgentError as exc:
            if exc.status != 404:
                raise


def _accepted(data: dict | AgentTurn, session: str, previous: str = "") -> AgentTurn:
    if isinstance(data, AgentTurn):
        return data
    if data.get("conversationId", session) != session:
        raise AgentError()
    turn_id = data.get("responseId") or (previous if data.get("duplicate") else "")
    return AgentTurn(_id(turn_id), "in_progress")
