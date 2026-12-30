"""Run the private tutoring worker on the gateway's loopback network only."""

import asyncio
import json
import secrets
from contextlib import aclosing, asynccontextmanager

import httpx
import uvicorn
from dotenv import dotenv_values
from fastapi import FastAPI, HTTPException, Request

from .control import settings
from .live_board import Turn, answer
from .live_gateway import TurnResponse
from .live_quiz import QuizContext, make_quiz
from .live_voice import speak, worker_listen
from .practice_translation import TranslationRequest, translate
from .sarvam import ReplyError
from .semantic_notes import SemanticUnavailable, retrieve


async def _keepalive(events):
    # Provider reads and speech already detect stalls. A full drawing step may
    # take longer than the loopback read timeout even as tokens keep arriving.
    async with aclosing(events):
        while True:
            pending = asyncio.create_task(anext(events, None))
            try:
                while not pending.done():
                    await asyncio.wait({pending}, timeout=15)
                    if not pending.done():
                        yield "\n"
                line = pending.result()
            finally:
                if not pending.done():
                    pending.cancel()
                    await asyncio.gather(pending, return_exceptions=True)
            if line is None:
                return
            yield line


def worker(secret: str, sarvam_key: str, *, cerebras_key: str, transport=None):
    if not sarvam_key or len(secret) < 32:
        raise ValueError("Missing tutor worker configuration.")
    if not cerebras_key.strip():
        raise ValueError("CEREBRAS_API_KEY is required for live tutoring.")

    @asynccontextmanager
    async def life(app):
        async with httpx.AsyncClient(
            transport=transport, timeout=httpx.Timeout(45, connect=8), trust_env=False
        ) as client:
            app.state.client = client
            yield

    app = FastAPI(lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
    worker_listen(app, secret, sarvam_key)

    def verify(request: Request):
        if not secrets.compare_digest(
            request.headers.get("authorization", "").encode(), ("Bearer " + secret).encode()
        ):
            raise HTTPException(401)

    @app.post("/translate-practice")
    async def translation(request: Request, task: TranslationRequest):
        verify(request)
        try:
            async with asyncio.timeout(24):
                return await translate(app.state.client, sarvam_key, task)
        except (httpx.HTTPError, ReplyError, TimeoutError, ValueError, TypeError, AttributeError):
            raise HTTPException(502, "Translation unavailable.") from None

    @app.post("/quiz")
    async def quiz(request: Request, task: QuizContext):
        verify(request)
        try:
            async with asyncio.timeout(45):
                return await make_quiz(app.state.client, cerebras_key, task)
        except (httpx.HTTPError, ReplyError, TimeoutError, ValueError, TypeError, AttributeError):
            raise HTTPException(502, "Quiz unavailable.") from None

    @app.post("/turn")
    async def teach(request: Request, turn: Turn):
        verify(request)

        async def events():
            try:
                clock = asyncio.get_running_loop().time
                start = clock()
                timings = {}
                attribution = {}
                if turn.cue.get("hasNotes"):
                    mode, excerpts = "unavailable", []
                    if turn.search is not None:
                        try:
                            excerpts = await retrieve(
                                turn.search, turn.request.question, app.state.client, sarvam_key
                            )
                            mode = "semantic" if turn.search["large"] else "local"
                        except SemanticUnavailable as exc:
                            mode, excerpts = "fallback", exc.matches
                    turn.cue["notes"] = excerpts
                    attribution = {
                        "noteSearch": mode,
                        "notePages": [e["page"] for e in excerpts],
                    }
                source = answer(app.state.client, cerebras_key, turn)
                if turn.request.spoken:
                    source = speak(
                        source, sarvam_key, turn.request.language or turn.cue["language"]
                    )
                async with aclosing(source):
                    async for event in source:
                        elapsed = round((clock() - start) * 1000)
                        if event["type"] == "step":
                            timings.setdefault("firstStepMs", elapsed)
                        elif event["type"] == "audio" and event.get("pcm"):
                            timings.setdefault("firstAudioMs", elapsed)
                        elif event["type"] == "done":
                            event = {**event, "timings": timings, **attribution}
                        yield json.dumps(event, ensure_ascii=False) + "\n"
            except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError, TimeoutError):
                yield '{"type":"error"}\n'

        return TurnResponse(_keepalive(events()), media_type="application/x-ndjson")

    return app


def main():
    env = settings()
    if env.get("CHALK_ENABLE_LIVE") != "1":
        raise SystemExit("Enable CHALK_ENABLE_LIVE in the private worker first.")
    keys = dotenv_values(".env", encoding="utf-8-sig", interpolate=False)
    uvicorn.run(
        worker(
            env.get("CHALK_LIVE_SECRET", ""),
            env.get("SARVAM_API_KEY") or keys.get("SARVAM_API_KEY") or "",
            cerebras_key=env.get("CEREBRAS_API_KEY") or keys.get("CEREBRAS_API_KEY") or "",
        ),
        host="127.0.0.1",
        port=8794,
        access_log=False,
    )


if __name__ == "__main__":
    main()
