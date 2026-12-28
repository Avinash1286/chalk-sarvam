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
from .live_voice import speak, worker_listen
from .practice_translation import TranslationRequest, translate
from .sarvam import ReplyError
from .semantic_notes import SemanticUnavailable, retrieve


def worker(secret: str, key: str, *, transport=None):
    if not key or len(secret) < 32:
        raise ValueError("Missing tutor worker configuration.")

    @asynccontextmanager
    async def life(app):
        async with httpx.AsyncClient(
            transport=transport, timeout=httpx.Timeout(45, connect=8), trust_env=False
        ) as client:
            app.state.client = client
            yield

    app = FastAPI(lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
    worker_listen(app, secret, key)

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
                return await translate(app.state.client, key, task)
        except (httpx.HTTPError, ReplyError, TimeoutError, ValueError, TypeError, AttributeError):
            raise HTTPException(502, "Translation unavailable.") from None

    @app.post("/turn")
    async def teach(request: Request, turn: Turn):
        verify(request)

        async def events():
            try:
                async with asyncio.timeout(90):
                    clock = asyncio.get_running_loop().time
                    start = clock()
                    timings = {}
                    attribution = {}
                    if turn.cue.get("hasNotes"):
                        mode, excerpts = "unavailable", []
                        if turn.search is not None:
                            try:
                                excerpts = await retrieve(
                                    turn.search, turn.request.question, app.state.client, key
                                )
                                mode = "semantic" if turn.search["large"] else "local"
                            except SemanticUnavailable as exc:
                                mode, excerpts = "fallback", exc.matches
                        turn.cue["notes"] = excerpts
                        attribution = {
                            "noteSearch": mode,
                            "notePages": [e["page"] for e in excerpts],
                        }
                    source = answer(app.state.client, key, turn)
                    if turn.request.spoken:
                        source = speak(source, key, turn.request.language or turn.cue["language"])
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

        return TurnResponse(events(), media_type="application/x-ndjson")

    return app


def main():
    env = settings()
    if env.get("CHALK_ENABLE_LIVE") != "1":
        raise SystemExit("Enable CHALK_ENABLE_LIVE in the private worker first.")
    key = env.get("SARVAM_API_KEY") or dotenv_values(
        ".env", encoding="utf-8-sig", interpolate=False
    ).get("SARVAM_API_KEY")
    uvicorn.run(
        worker(env.get("CHALK_LIVE_SECRET", ""), key), host="127.0.0.1", port=8794, access_log=False
    )


if __name__ == "__main__":
    main()
