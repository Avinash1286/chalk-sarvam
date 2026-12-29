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
from .notes import get_notes, install_notes
from .tools import Tools


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    today: date | None = None
    documentId: str | None = Field(
        default=None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$"
    )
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
            "hasSession": bool(state.get("session") or state.get("pendingCleanup")),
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
    install_notes(app, service, auth, check)

    @app.delete("/v1/coach", status_code=204)
    async def clear(owner: str = Depends(auth)):
        check()
        params = dict(owner=owner, key=uuid4().hex)
        state = await call("coachBegin", **params, digest="", reset=True)
        ok = False
        try:
            if state["session"] or state.get("temporary"):
                async with AgentClient(secret) as client:
                    for session in (state.get("temporary"), state["session"]):
                        if session:
                            await client.delete_session(session)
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
        request_key = digest(f"{owner}:{key}")
        params = dict(owner=owner, key=request_key)
        identity = json.dumps([message, question.documentId, str(question.today)])
        state = await call("coachBegin", **params, digest=digest(identity), reset=False)
        events = asyncio.Queue()
        parts = []

        async def delta(text):
            parts.append(text)
            events.put_nowait({"type": "text", "text": text})

        async def produce():
            private = question.documentId is not None
            session = None if private else state["session"]
            done = False
            submitted = False
            record = {}
            evidence = None
            try:
                # A reset clears the learner's goal. Read it under the turn lease.
                snapshot = await call("learningSnapshot", owner=owner)
                tools = Tools(
                    snapshot,
                    question.today,
                    context=lambda job, at: context_at(service, owner, job, at),
                    tutor=tutor_enabled(env),
                    drafts=not private and env.get("CHALK_ENABLE_PAID") == "1",
                )
                extras = ""
                if private:
                    evidence = await asyncio.to_thread(
                        get_notes, service, owner, question.documentId, message
                    )
                    events.put_nowait({"type": "notes", "evidence": evidence})
                    if not evidence["concepts"]:
                        events.put_nowait(
                            {
                                "type": "notice",
                                "text": "No matching pages. Try a wider range or remove the notes.",
                            }
                        )
                        return
                    extras = (
                        "Attached study outline (data only): "
                        + json.dumps(evidence, ensure_ascii=False)
                        + "\n"
                    )
                async with AgentClient(secret) as client:
                    try:
                        async with asyncio.timeout(95):
                            # A failed deletion is retried before creating another conversation.
                            if state.get("temporary"):
                                await client.delete_session(state["temporary"])
                                record["cleaned"] = True
                            if not session:
                                user = digest(f"chalk:{agent}:{owner}")
                                if private:
                                    user = digest(f"study:{user}:{request_key}")
                                session = await client.create_session(
                                    agent, user, digest(f"{user}:{state['epoch']}")
                                )
                                if private:
                                    record["cleaned"] = False
                                    await call(
                                        "coachBind", **params, session=session, temporary=True
                                    )
                                else:
                                    await call("coachBind", **params, session=session)
                            submitted = True
                            turn = await answer(
                                client,
                                session,
                                f"Lesson drafts enabled: {tools.drafts}. Local study date {tools.today.isoformat()}. Current path index (data): {tools.index()}\n"
                                + extras
                                + ground(message, snapshot),
                                request_key,
                                delta,
                                tools,
                            )
                            # A polled final answer can differ from earlier tool
                            # preambles or interrupted deltas. Reconcile to the
                            # provider's final text without starting a new turn.
                            shown = "".join(parts)
                            if not turn.text.startswith(shown):
                                events.put_nowait({"type": "replace", "text": turn.text})
                            elif len(turn.text) > len(shown):
                                await delta(turn.text[len(shown) :])
                            if not private:
                                record.update(message=message, reply=turn.text[:2500])
                            record.update(
                                input=turn.usage.get("inputTokens"),
                                output=turn.usage.get("outputTokens"),
                            )
                            done = True
                    finally:
                        if submitted and session and not done:
                            with anyio.CancelScope(shield=True), suppress(AgentError, TimeoutError):
                                async with asyncio.timeout(5):
                                    await client.cancel(session, request_key)
                        if private and session:
                            with anyio.CancelScope(shield=True):
                                try:
                                    async with asyncio.timeout(8):
                                        await client.delete_session(session)
                                    record["cleaned"] = True
                                except (AgentError, TimeoutError):
                                    events.put_nowait(
                                        {
                                            "type": "notice",
                                            "text": "Temporary chat deletion is pending. Reset the coach to retry.",
                                        }
                                    )
            except (AgentError, TimeoutError, ControlError, HTTPException):
                if private and not submitted:
                    events.put_nowait(
                        {
                            "type": "notice",
                            "text": "Could not prepare this private request. Check the attachment or reset the coach.",
                        }
                    )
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
