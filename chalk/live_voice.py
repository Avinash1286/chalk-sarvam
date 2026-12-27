"""Bounded full-duplex speech transport. Only the loopback worker sees Sarvam credentials."""

import asyncio
import base64
import json
import secrets
from contextlib import AsyncExitStack, suppress
from uuid import UUID

from fastapi import WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from .control import ControlError
from .languages import LANGUAGES, Language
from .live_context import context_at
from .live_gateway import WORKER, admit, enabled, finish
from .live_speech import Ear, SpeechError, Voice


async def speak(events, key, language):
    # Speech for each complete step is synthesized once. A WebSocket outage
    # degrades to the same text and drawing, without resubmitting any phrase.
    speaker = LANGUAGES[language].default_voice
    async with AsyncExitStack() as stack:
        voice = None
        failed = False
        async for event in events:
            if event["type"] == "step" and not failed:
                try:
                    if voice is None:
                        voice = await stack.enter_async_context(Voice(key, language, speaker))
                    data = bytearray()
                    async for chunk in voice.say(event["step"]["say"]):
                        if len(data) + len(chunk) > 2_880_000:
                            raise SpeechError("protocol")
                        data.extend(chunk)
                    event["pcm"] = base64.b64encode(data).decode("ascii")
                except SpeechError:
                    failed = True
            yield event


async def duplex(a, b):
    tasks = [asyncio.create_task(a), asyncio.create_task(b)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def worker_listen(app, secret, key):
    @app.websocket("/ear")
    async def hear(ws: WebSocket):
        if not secrets.compare_digest(
            ws.headers.get("authorization", "").encode(), ("Bearer " + secret).encode()
        ):
            return await ws.close(code=1008)
        await ws.accept()
        try:
            async with asyncio.timeout(185):
                options = await ws.receive_json()
                async with Ear(key, options["language"], options["terms"]) as ear:
                    await ws.send_json({"type": "ready"})

                    async def capture():
                        while True:
                            await ear.send(await ws.receive_bytes())

                    async def transcripts():
                        async for event in ear.events():
                            await ws.send_json(event)

                    await duplex(capture(), transcripts())
        except (SpeechError, TimeoutError, ValueError, KeyError, WebSocketDisconnect, OSError):
            pass
        finally:
            with suppress(RuntimeError, WebSocketDisconnect):
                await ws.close()


def gateway_listen(app, service, env, accounts, hosted):
    @app.websocket("/v1/jobs/{job}/listen")
    async def listen(
        ws: WebSocket, job: str, atMs: int, session: UUID, language: Language | None = None
    ):
        expected = ("https://" if ws.url.scheme == "wss" else "http://") + ws.url.netloc
        if (
            not enabled(env)
            or ws.headers.get("origin") != expected
            or hosted
            and hosted.origin != expected
            or not 0 <= atMs <= 2**53 - 1
        ):
            return await ws.close(code=1008)
        receipt = None
        ended = False
        try:
            record = await run_in_threadpool(
                accounts.lookup, ws.cookies.get(accounts.cookie), "studio"
            )
            if not record:
                return await ws.close(code=1008)
            owner = record["owner"]
            cue = await run_in_threadpool(context_at, service, owner, job, atMs)
            receipt = await admit(service, owner, job, "mic." + str(session))
            await ws.accept()
            terms = [r["label"] for r in cue["regions"] if r["kind"] == "text"]
            async with (
                asyncio.timeout(180),
                connect(
                    WORKER.replace("http:", "ws:") + "/ear",
                    additional_headers={"Authorization": "Bearer " + env["CHALK_LIVE_SECRET"]},
                    proxy=None,
                    open_timeout=6,
                    close_timeout=1,
                    max_size=16_384,
                ) as upstream,
            ):
                await upstream.send(
                    json.dumps({"language": language or cue["language"], "terms": terms})
                )

                async def incoming():
                    received = 0
                    start = asyncio.get_running_loop().time()
                    while True:
                        try:
                            frame = await ws.receive_bytes()
                        except WebSocketDisconnect as exc:
                            nonlocal ended
                            ended = exc.code in (1000, 1001, 1005)
                            return
                        received += len(frame)
                        elapsed = asyncio.get_running_loop().time() - start
                        if len(frame) != 3200 or received > (elapsed + 2) * 32000:
                            return
                        await upstream.send(frame)

                async def outgoing():
                    async for text in upstream:
                        await ws.send_text(text)

                await duplex(incoming(), outgoing())
        except (
            ControlError,
            WebSocketException,
            TimeoutError,
            WebSocketDisconnect,
            OSError,
            KeyError,
        ):
            pass
        finally:
            with suppress(RuntimeError, WebSocketDisconnect):
                await ws.close()
            if receipt:
                await finish(service, receipt, {} if ended else None)
