"""Sarvam wire protocol fixtures, with no provider calls or keys."""

import asyncio
import json

import httpx
import pytest

from chalk.learning_agent.client import AgentCall, AgentClient, AgentError, AgentTurn

CALL = {"toolCallId": "c-1", "name": "get_progress", "arguments": {"lesson": "l1"}}


def harness(*replies):
    steps = iter(replies)
    requests = []

    def handler(request):
        assert request.url.host == "chat.sarvamclaw.sarvam.ai"
        assert request.headers["authorization"] == "Bearer test"
        assert request.headers["x-panja-origin"] == "managed_agents"
        assert "api-subscription-key" not in request.headers
        if request.method != "GET":
            assert request.headers.get("idempotency-key")
        requests.append(request)
        data = next(steps)
        if isinstance(data, Exception):
            raise data
        if isinstance(data, httpx.Response):
            return data
        return httpx.Response(200, json=data)

    return AgentClient("test", transport=httpx.MockTransport(handler)), requests


def stream(*events):
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream; charset=UTF-8"},
        text=": hello\n\n" + "".join(f"data: {json.dumps(event)}\n\n" for event in events),
    )


def test_private_versioned_agent_and_bound_session():
    client, seen = harness(
        {"id": "ag"}, {"version": 3}, {}, {}, {}, {"version": 7}, {}, {"id": "s"}
    )
    fn = {"name": "get_progress", "description": "Study record", "parameters": {"type": "object"}}

    async def run():
        async with client:
            assert await client.bootstrap("Chalk", "Coach", "v1") == "ag"
            assert await client.revise("ag", "Coach again", "v2", functions=[fn]) == 7
            assert await client.create_session("ag", "anon_1", "unique-1") == "s"

    asyncio.run(run())
    assert [r.url.path for r in seen] == [
        "/v2/agents",
        "/v2/agents/ag/versions",
        "/v2/agents/ag/deploy",
        "/v1/agents/ag/instructions",
        "/v1/agents/ag/settings",
        "/v2/agents/ag/versions",
        "/v2/agents/ag/deploy",
        "/v1/conversations",
    ]
    assert len({r.headers["Idempotency-Key"] for r in seen}) == len(seen)
    body = [json.loads(r.content) for r in seen]
    settings = body[0]["settings"]
    assert settings["require_end_user"] and not any(settings["builtin_tools"].values())
    assert settings["model"] == "deepseekv4.1-flash-1017"
    assert settings["tool_policy"]["default"] == "deny"
    assert body[2] == {"version": 3} and body[6] == {"version": 7}
    assert body[3] == {"data": "Coach again"}
    assert body[4]["functions"] == [fn]
    assert body[4]["tool_policy"]["rules"] == [{"match": "get_progress", "action": "allow"}]
    assert body[7] == {"agentId": "ag", "endUserId": "anon_1"}


def test_unicode_stream_only_speaks_public_text_and_resumes_actions():
    usage = {"inputTokens": 120, "outputTokens": 20, "cachedInputTokens": 10}
    client, seen = harness(
        stream(
            {"type": "start", "messageId": "a"},
            {"type": "reasoning-delta", "delta": "private"},
            {"type": "data-function-call-request", "data": {"requestId": "r", "calls": [CALL]}},
            {"type": "finish", "finishReason": "tool-calls"},
        ),
        stream(
            {"type": "start", "messageId": "b"},
            {"type": "text-delta", "delta": "चलिए "},
            {"type": "text-delta", "delta": "सीखें"},
            {"type": "finish", "messageMetadata": {"usage": usage}},
        ),
    )
    deltas = []

    async def delta(text):
        deltas.append(text)

    async def run():
        async with client:
            turn = await client.turn("s", "Explain", "k", on_delta=delta)
            assert turn.status == "requires_action"
            assert turn.calls == [AgentCall("r", "c-1", "get_progress", {"lesson": "l1"})]
            return await client.results("s", turn.id, "r", {"c-1": "{}"}, on_delta=delta)

    assert asyncio.run(run()) == AgentTurn("b", "completed", "चलिए सीखें", usage=usage)
    assert deltas == ["चलिए ", "सीखें"]
    assert seen[1].headers["Idempotency-Key"] == "r"
    assert json.loads(seen[1].content) == {
        "requestId": "r",
        "stream": True,
        "results": [{"toolCallId": "c-1", "output": "{}", "isError": False}],
    }


def test_poll_after_disconnect_does_not_send_another_turn():
    client, seen = harness(
        stream({"type": "start", "messageId": "m"}, {"type": "data-stream-interrupted"}),
        {
            "conversationId": "s",
            "id": "m",
            "status": "requires_action",
            "requiredActions": [dict(CALL, requestId="r", type="function_call")],
        },
        {"duplicate": True},
        {"id": "m", "conversationId": "s", "status": "completed", "usage": {"outputTokens": 1}},
        {
            "status": "completed",
            "responseId": "m",
            "output": [
                {
                    "role": "assistant",
                    "parts": [
                        {"type": "reasoning", "text": "hidden"},
                        {"type": "text", "text": "answer"},
                    ],
                }
            ],
        },
    )

    async def run():
        async with client:
            turn = await client.turn("s", "ask", "key")
            assert turn == AgentTurn("m", "in_progress")
            turn = await client.poll("s", turn.id)
            (call,) = turn.calls
            continuation = await client.results(
                "s", turn.id, call.request_id, {call.tool_call_id: "ok"}
            )
            return await client.poll("s", continuation.id)

    assert asyncio.run(run()) == AgentTurn("m", "completed", "answer", usage={"outputTokens": 1})
    assert sum(r.url.path == "/v1/responses" for r in seen) == 1


def test_replay_uses_same_message_id_and_transport_errors_are_sanitized():
    client, seen = harness(
        httpx.ReadTimeout("private"),
        {"responseId": "m", "duplicate": True},
        {},
        httpx.Response(404),
    )

    async def run():
        async with client:
            with pytest.raises(AgentError) as exc:
                await client.turn("s", "text", "abc")
            assert "private" not in str(exc.value)
            assert (await client.turn("s", "text", "abc")).id == "m"
            await client.cancel("s", "m")
            await client.delete_session("s")

    asyncio.run(run())
    assert seen[0].content == seen[1].content
    assert seen[0].headers["idempotency-key"] == seen[1].headers["idempotency-key"]
    assert seen[2].url.path.endswith("/s/stop")
    assert seen[3].method == "DELETE" and seen[3].url.path.endswith("/s")


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(307, headers={"location": "https://example.invalid/"}),
        httpx.Response(401, json={"code": "CHAT_UNAUTHORIZED", "message": "private"}),
        {"conversationId": "another", "responseId": "m"},
        stream({"type": "start", "messageId": "m"}, {"type": "data-approval-request"}),
        stream(
            {"type": "start", "messageId": "m"},
            {"type": "data-function-call-request", "data": None},
        ),
        stream(
            {"type": "start", "messageId": "m"},
            {"type": "finish", "messageMetadata": {"usage": "invalid"}},
        ),
        stream({"type": "start", "messageId": "../escape"}),
    ],
)
def test_rejects_redirects_foreign_sessions_and_unsupported_actions(response):
    client, seen = harness(response)

    async def run():
        async with client:
            with pytest.raises(AgentError) as exc:
                await client.turn("s", "text", "key")
            assert "private" not in str(exc.value)
            with pytest.raises(AgentError):
                await client.delete_session("../escape")

    asyncio.run(run())
    assert len(seen) == 1
