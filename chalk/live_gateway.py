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
from .documents import snapshot
from .live_board import Feedback, Question, Turn
from .live_context import context_at
from .live_quiz import Quiz, QuizContext, QuizSelection
from .practice_translation import ExerciseText, Selection, Translation, TranslationRequest
from .semantic_notes import prepare_search
from .sources import practice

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


def note_search(service, owner, job, question, scene):
    lesson = service.call("status", owner=owner, id=job)
    study = (lesson.get("details") or {}).get("study")
    if not study or lesson["status"] == "cancelled":
        raise HTTPException(404, "Lesson unavailable.")
    try:
        doc = service.call("document", owner=owner, id=study["document"])
        data = snapshot(service, doc)
    except ControlError as exc:
        if exc.status == 404:
            return None
        raise
    ids = lesson.get("sourceIds", [])
    if scene is None:
        current = {concept for group in ids for concept in group}
    else:
        current = set(ids[scene - 1]) if 0 < scene <= len(ids) else set()
    pages = [p for c in data["concepts"] if c["id"] in current for p in c["pages"]]
    # A selected lesson range limits narration. An explicit tutor question
    # can draw on a different page from the same owner's linked document.
    return prepare_search(data["pages"], question, pages)


def install_live(app, service, env, auth, *, transport=None):
    @app.post("/v1/jobs/{job}/practice/translation")
    async def translation(
        request: Request, job: str, selection: Selection, key: Key, owner: str = Depends(auth)
    ):
        browser_write(request)
        if not enabled(env):
            raise HTTPException(403, "Live tutoring is disabled.")
        # Resolve through the owner's existing page selection. Never translate
        # arbitrary browser text or send grading, timing or document metadata.
        data = await run_in_threadpool(practice, service, owner, job)
        item = next((q for q in data["items"] if q["id"] == selection.concept), None)
        if not item:
            raise HTTPException(404, "Practice question unavailable.")
        task = TranslationRequest(
            language=selection.language,
            source=ExerciseText(**{field: item[field] for field in ExerciseText.model_fields}),
        )
        usage = None
        receipt = await admit(service, owner, job, key)
        try:
            async with httpx.AsyncClient(
                transport=transport, trust_env=False, timeout=27
            ) as client:
                response = await client.post(
                    WORKER + "/translate-practice",
                    headers={"Authorization": "Bearer " + env["CHALK_LIVE_SECRET"]},
                    json=task.model_dump(),
                )
                response.raise_for_status()
                payload = response.json()
                usage = {
                    k: int(payload["usage"][k]) for k in ("prompt_tokens", "completion_tokens")
                }
                return Translation.model_validate(payload["translation"])
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            raise HTTPException(
                502, "Could not verify the translation. Keep the original."
            ) from None
        finally:
            await finish(service, receipt, usage)

    @app.post("/v1/jobs/{job}/tutor/quiz")
    async def quiz(
        request: Request, job: str, selection: QuizSelection, key: Key, owner: str = Depends(auth)
    ):
        browser_write(request)
        if not enabled(env):
            raise HTTPException(403, "Live tutoring is disabled.")
        cue = await run_in_threadpool(context_at, service, owner, job, selection.atMs)
        task = QuizContext.from_cue(cue)
        usage = None
        receipt = await admit(service, owner, job, key)
        try:
            async with httpx.AsyncClient(
                transport=transport, trust_env=False, timeout=50
            ) as client:
                response = await client.post(
                    WORKER + "/quiz",
                    headers={"Authorization": "Bearer " + env["CHALK_LIVE_SECRET"]},
                    json=task.model_dump(),
                )
                response.raise_for_status()
                payload = response.json()
                usage = {
                    k: int(payload["usage"][k]) for k in ("prompt_tokens", "completion_tokens")
                }
                return Quiz.model_validate(payload["quiz"])
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            raise HTTPException(502, "Could not prepare the quiz.") from None
        finally:
            await finish(service, receipt, usage)

    @app.post("/v1/jobs/{job}/tutor")
    async def tutor(
        request: Request, job: str, question: Question, key: Key, owner: str = Depends(auth)
    ):
        browser_write(request)
        if not enabled(env):
            raise HTTPException(403, "Live tutoring is disabled.")
        teaching = question.intent == "teach_back"
        cue = await run_in_threadpool(
            context_at, service, owner, job, question.atMs, teach_back=teaching
        )
        if teaching and not cue.get("lines"):
            raise HTTPException(409, "The full lesson transcript is unavailable.")
        if question.region:
            part = next((r for r in cue.get("regions", []) if r["id"] == question.region), None)
            if not part:
                raise HTTPException(409, "That part is unavailable at this time.")
            cue = {**cue, "selected": part}
        search = None
        if cue.get("hasNotes"):
            search = await run_in_threadpool(
                note_search, service, owner, job, question.question, cue.get("scene")
            )
        turn = Turn(cue=cue, request=question, search=search)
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
                        if not line:
                            # A worker heartbeat keeps the proxy open, without adding a
                            # browser event or breaking an outstanding step/audio pair.
                            yield " "
                            continue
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
                                and 0 <= v < float("inf")
                            }
                            result = {"type": "done", "timings": times}
                            if teaching:
                                feedback = Feedback.model_validate(event["feedback"])
                                if feedback.line > len(cue["lines"]):
                                    break
                                # Only the owner's recorded cue can provide the quote and time.
                                result["feedback"] = {
                                    **feedback.for_player(),
                                    "source": cue["lines"][feedback.line - 1],
                                }
                            if cue.get("hasNotes") and event.get("noteSearch") in (
                                "local",
                                "semantic",
                                "fallback",
                                "unavailable",
                            ):
                                pages = [
                                    p
                                    for p in event.get("notePages", [])
                                    if type(p) is int and p > 0
                                ]
                                result.update(notePages=pages[:4], noteSearch=event["noteSearch"])
                            yield json.dumps(result) + "\n"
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
