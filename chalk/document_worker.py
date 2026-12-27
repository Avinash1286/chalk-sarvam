"""One private document lane alongside active video and dictation work."""

import json
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread

import httpx
from dotenv import dotenv_values

from .concepts import extract_concepts
from .control import ControlError
from .document_vision import parse_scans
from .run import RunError, _encode
from .study_practice import create_practice


def process_document(service, claim, key, *, transport=None):
    lease = {"id": claim["id"], "lease": claim["lease"]}
    stop = Event()

    def check():
        if stop.is_set():
            raise ControlError(409)
        service.call("heartbeatDocument", **lease)

    def beat():
        while not stop.wait(15):
            try:
                check()
            except ControlError:
                stop.set()

    renewal = Thread(target=beat, daemon=True)
    renewal.start()
    try:
        pages = json.loads(b"".join(service.chunks(claim["parsed"])))
        data = b"".join(service.chunks(claim["pdf"])) if any(p["needsOcr"] for p in pages) else b""
        # Convex fences paid work even if the worker disappears.
        with (
            TemporaryDirectory() as temp,
            httpx.Client(
                transport=transport, timeout=httpx.Timeout(180, connect=10), trust_env=False
            ) as client,
        ):
            root = Path(temp) / claim["id"]
            root.mkdir(mode=0o700)
            pages = parse_scans(
                data, pages, claim["language"], root, key, check=check, transport=transport
            )
            concepts = extract_concepts(pages, root, key, client, check=check)
            try:
                practice = create_practice(concepts, root, key, client, check=check)
            except RunError:
                # Retain the useful outline. The gateway can still build recall cards
                # from in-range excerpts without another paid request.
                practice = []
            check()
            result = service.upload(
                _encode({"pages": pages, "concepts": concepts, "practice": practice}),
                "application/json",
            )
            service.call("finishDocument", **lease, analysis=result)
    except Exception as exc:
        print(f"Note analysis stopped ({type(exc).__name__}).", flush=True)
        with suppress(ControlError):
            service.call("finishDocument", **lease)
    finally:
        stop.set()
        renewal.join()


def start_documents(service, env, *, transport=None):
    if env.get("CHALK_ENABLE_PAID") != "1":
        return lambda: None
    key = env.get("SARVAM_API_KEY") or dotenv_values(
        ".env", encoding="utf-8-sig", interpolate=False
    ).get("SARVAM_API_KEY")
    if not key:
        return lambda: None
    stop = Event()

    def listen():
        while not stop.is_set():
            try:
                claim = service.call("claimDocument")
                if claim:
                    process_document(service, claim, key, transport=transport)
                else:
                    stop.wait(1)
            except ControlError:
                stop.wait(2)

    thread = Thread(target=listen, name="notes", daemon=True)
    thread.start()

    def shutdown():
        stop.set()
        thread.join()

    return shutdown
