"""Authenticate and project lesson context before invoking the loopback tutor."""

import asyncio
import hashlib
import json

import httpx
from anyio import CancelScope
from fastapi import Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from .accounts import Key, browser_write
from .control import ControlError
from .live_board import Question, Turn
from .live_context import context_at

WORKER = "http://127.0.0.1:8794"


class TurnResponse(StreamingResponse):
    async def stream_response(self, send):
        # Starlette can repeatedly cancel the sender on disconnect. Deliver one
        # cancellation so the HTTP reader and speech socket can actually close.
        sender = asyncio.create_task(super().stream_response(send))
        try:
            await asyncio.shield(sender)
        finally:
            with CancelScope(shield=True):
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)
                # A failed ASGI send leaves the generator suspended at yield.
                await self.body_iterator.aclose()


def enabled(env):
    secret = env.get("CHALK_LIVE_SECRET", "")
    return (
        env.get("CHALK_ENABLE_LIVE") == "1"
        and len(secret) >= 32
        and secret
        not in (
            env.get("CHALK_API_TOKEN"),
            env.get("CHALK_GATEWAY_SECRET"),
            env.get("CHALK_WORKER_SECRET"),
        )
    )


async def admit(service, owner, job, key):
    digest = hashlib.sha256(f"{owner}:{key}".encode()).hexdigest()
    return await run_in_threadpool(service.call, "admitTutor", owner=owner, id=job, digest=digest)


async def finish(service, receipt, usage):
    data = {"receipt": receipt, "outcome": "interrupted" if usage is None else "complete"}
    if usage:
        data.update(inputTokens=usage["prompt_tokens"], outputTokens=usage["completion_tokens"])
    try:
        await run_in_threadpool(service.call, "finishTutor", **data)
    except ControlError:
        # The original admission still blocks re-dispatch after an ambiguous result.
        pass


def install_live(app, service, env, auth, *, transport=None):
    @app.post("/v1/jobs/{job}/tutor")
    async def tutor(
        request: Request, job: str, question: Question, key: Key, owner: str = Depends(auth)
    ):
        browser_write(request)
        if not enabled(env):
            raise HTTPException(403, "Live tutoring is disabled.")
        cue = await run_in_threadpool(context_at, service, owner, job, question.atMs)
        if question.region:
            part = next((r for r in cue.get("regions", []) if r["id"] == question.region), None)
            if not part:
                raise HTTPException(409, "That part is unavailable at this time.")
            cue = {**cue, "selected": part}
        turn = Turn(cue=cue, request=question)
        receipt = await admit(service, owner, job, key)
        headers = {"Authorization": "Bearer " + env["CHALK_LIVE_SECRET"]}

        async def relay():
            usage = None
            pending = False
            steps = 0
            try:
                async with (
                    httpx.AsyncClient(transport=transport, trust_env=False, timeout=55) as client,
                    client.stream(
                        "POST", WORKER + "/turn", json=turn.model_dump(), headers=headers
                    ) as res,
                ):
                    res.raise_for_status()
                    async for line in res.aiter_lines():
                        event = json.loads(line)
                        kind = event["type"]
                        if pending:
                            if kind != "audio":
                                break
                            pending = False
                        elif kind == "step":
                            steps += 1
                            pending = event.get("audioPending", False)
                        elif kind == "done" and steps:
                            usage = event["usage"]
                            # Expose durations only. Receipts and token counts stay private.
                            times = {
                                k: v
                                for k, v in event.get("timings", {}).items()
                                if k in ("firstStepMs", "firstAudioMs")
                                and type(v) in (int, float)
                                and 0 <= v <= 90000
                            }
                            yield json.dumps({"type": "done", "timings": times}) + "\n"
                            return
                        else:
                            break
                        yield line + "\n"
            except (httpx.HTTPError, ValueError, KeyError):
                pass
            finally:
                # A dropped browser stream must still settle its admission once.
                await finish(service, receipt, usage)
            yield '{"type":"error"}\n'

        return TurnResponse(
            relay(), media_type="application/x-ndjson", headers={"X-Accel-Buffering": "no"}
        )
