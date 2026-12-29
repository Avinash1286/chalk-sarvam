"""Stream private coach replies. Provider IDs and keys stay on the server."""

import asyncio
import json
from contextlib import suppress
from datetime import date
from hashlib import sha256
from uuid import uuid4

import anyio
from fastapi import Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ..accounts import Key
from ..control import ControlError
from ..live_context import context_at
from ..live_gateway import enabled as tutor_enabled
from .briefing import install_briefing
from .client import AgentClient, AgentError
from .memory import Goal, ground
from .tools import Tools


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    today: date | None = None
    message: str = Field(min_length=1, max_length=1200)


def digest(value):
    return sha256(value.encode()).hexdigest()


async def answer(client, session, message, key, delta, tools):
    turn = await client.turn(session, message, key, on_delta=delta)
    seen = set()
    while turn.status in ("in_progress", "requires_action"):
        if turn.status == "in_progress":
            await asyncio.sleep(0.5)
            turn = await client.poll(session, turn.id)
            continue
        outputs = await asyncio.to_thread(tools.results, turn.calls)
        rid = turn.calls[0].request_id
        if rid in seen:
            raise AgentError()
        seen.add(rid)
        turn = await client.results(session, turn.id, rid, outputs, on_delta=delta)
    if turn.status != "completed" or not turn.text.strip():
        raise AgentError()
    return turn


def install_coach(app, service, env, auth):
    agent = env.get("CHALK_COACH_AGENT_ID")
    secret = env.get("CHALK_COACH_API_KEY")
    enabled = bool(agent and secret and env.get("CHALK_ENABLE_COACH") == "1")

    @app.get("/v1/coach")
    def read(owner: str = Depends(auth)):
        if not enabled:
            return {"enabled": False, "history": []}
        state = service.call("coachRead", owner=owner)
        snapshot = service.call("learningSnapshot", owner=owner)
        return {
            "enabled": True,
            "canCreate": env.get("CHALK_ENABLE_PAID") == "1",
            "history": state["history"],
            "profile": snapshot.get("profile"),
        }

    @app.put("/v1/coach/goal")
    def save_goal(goal: Goal, owner: str = Depends(auth)):
        check()
        return service.call(
            "saveLearningGoal", owner=owner, **goal.model_dump(mode="json", exclude_none=True)
        )

    async def call(op, **kwargs):
        return await asyncio.to_thread(service.call, op, **kwargs)

    def check():
        if not enabled:
            raise HTTPException(403, "The private coach is offline.")

    install_briefing(app, service, auth, check)

    @app.delete("/v1/coach", status_code=204)
    async def clear(owner: str = Depends(auth)):
        check()
        params = dict(owner=owner, key=uuid4().hex)
        state = await call("coachBegin", **params, digest="", reset=True)
        ok = False
        try:
            if state["session"]:
                async with AgentClient(secret) as client:
                    await client.delete_session(state["session"])
            await call("pauseBriefing", owner=owner)
            await call("forgetLearning", owner=owner)
            ok = True
        except AgentError:
            raise HTTPException(503, "Could not confirm remote deletion.") from None
        finally:
            await call("coachFinish", **params, success=ok)

    @app.post("/v1/coach/turn")
    async def ask(question: Question, key: Key, owner: str = Depends(auth)):
        check()
        message = question.message
        snapshot = await call("learningSnapshot", owner=owner)
        request_key = digest(f"{owner}:{key}")
        params = dict(owner=owner, key=request_key)
        state = await call("coachBegin", **params, digest=digest(message), reset=False)
        tools = Tools(
            snapshot,
            question.today,
            context=lambda job, at: context_at(service, owner, job, at),
            tutor=tutor_enabled(env),
        )
        events = asyncio.Queue()
        parts = []

        async def delta(text):
            parts.append(text)
            events.put_nowait({"type": "text", "text": text})

        async def produce():
            session = state["session"]
            done = False
            record = {}
            try:
                async with AgentClient(secret) as client:
                    try:
                        async with asyncio.timeout(95):
                            if not session:
                                user = digest(f"chalk:{agent}:{owner}")
                                session = await client.create_session(
                                    agent, user, digest(f"{user}:{state['epoch']}")
                                )
                                await call("coachBind", **params, session=session)
                            turn = await answer(
                                client,
                                session,
                                f"Local study date {tools.today.isoformat()}. Current path index (data): {tools.index()}\n"
                                + ground(message, snapshot),
                                request_key,
                                delta,
                                tools,
                            )
                            if not parts:
                                await delta(turn.text)
                            elif turn.text.startswith("".join(parts)) and len(turn.text) > len(
                                "".join(parts)
                            ):
                                await delta(turn.text[len("".join(parts)) :])
                            record = dict(
                                message=message,
                                reply="".join(parts)[:2500],
                                input=turn.usage.get("inputTokens"),
                                output=turn.usage.get("outputTokens"),
                            )
                            done = True
                    finally:
                        if session and not done:
                            with anyio.CancelScope(shield=True), suppress(AgentError, TimeoutError):
                                async with asyncio.timeout(5):
                                    await client.cancel(session, request_key)
            except (AgentError, TimeoutError, ControlError):
                pass
            finally:
                with anyio.CancelScope(shield=True):
                    try:
                        await call(
                            "coachFinish",
                            **params,
                            success=done,
                            **{k: v for k, v in record.items() if v is not None},
                        )
                    except ControlError:
                        done = False
                    if done:
                        for action in tools.actions:
                            events.put_nowait({"type": "action", **action})
                    events.put_nowait({"type": "done" if done else "error"})

        async def body():
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(produce)
                while True:
                    event = await events.get()
                    yield json.dumps(event, ensure_ascii=False) + "\n"
                    if event["type"] in ("done", "error"):
                        break

        return StreamingResponse(
            body(), media_type="application/x-ndjson", headers={"X-Accel-Buffering": "no"}
        )
