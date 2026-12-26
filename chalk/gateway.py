"""Private, same-origin API and progressive playback for the local studio."""

import hashlib
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from .accounts import COOKIE, Accounts, SignIn
from .control import MAX_FILE, Control, ControlError, settings
from .delivery import Movies
from .options import Generation, Preferences, catalog
from .run import _encode

STUDIO = Path(__file__).resolve().parents[1] / "studio" / "dist"
PLAYER = Path(__file__).parent / "player"
HLS = PLAYER.parents[1] / "node_modules" / "hls.js" / "dist" / "hls.min.js"
Key = Annotated[
    str,
    Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9._:-]+$"),
]


class Passes:
    """One-time browser tickets and short-lived read access scoped to a single job."""

    def __init__(self):
        self.entries = {}
        self.lock = Lock()

    def issue(self, owner, job, *, ticket):
        token = secrets.token_urlsafe(32)
        now = time.monotonic()
        with self.lock:
            self.entries = {k: v for k, v in self.entries.items() if v[0] > now}
            self.entries[token] = (now + (60 if ticket else 3600), owner, job, ticket)
        return token

    def get(self, token, *, ticket):
        with self.lock:
            record = self.entries.get(token)
            if not record or record[3] != ticket or record[0] <= time.monotonic():
                raise HTTPException(401, "Private lesson. Request a new viewing link.")
            if ticket:
                del self.entries[token]
            return record[1:3]


def playlist(row):
    if row["status"] == "cancelled":
        raise HTTPException(410)
    if not row["segments"]:
        raise HTTPException(
            425, "The first segment is still being drawn.", headers={"Retry-After": "1"}
        )
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:6",
        "#EXT-X-PLAYLIST-TYPE:EVENT",
        "#EXT-X-TARGETDURATION:3",
        "#EXT-X-MEDIA-SEQUENCE:0",
        "#EXT-X-INDEPENDENT-SEGMENTS",
        "#EXT-X-START:TIME-OFFSET=0.0,PRECISE=YES",
    ]
    for i, seconds in enumerate(row["segments"]):
        lines.extend([f"#EXTINF:{seconds:.6f},", f"segments/{i}.ts"])
    if row["status"] in ("complete", "failed"):
        lines.append("#EXT-X-ENDLIST")
    return "\n".join(lines) + "\n"


def create_app(env=None, *, control=None):
    env = settings() if env is None else env
    tokens = [env["CHALK_API_TOKEN"], *filter(None, env.get("CHALK_EXTRA_TOKENS", "").split(","))]
    if any(
        len(k) < 32 or k in (env.get("CHALK_GATEWAY_SECRET"), env.get("CHALK_WORKER_SECRET"))
        for k in tokens
    ):
        raise ValueError("Generate separate private API and service tokens.")
    service = control or Control(env, "gateway")
    accounts = Accounts(env)
    passes = Passes()
    movies = Movies(service)

    @asynccontextmanager
    async def life(_):
        try:
            yield
        finally:
            service.close()
            movies.close()

    app = FastAPI(title="Chalk AI", version="0.5.0", lifespan=life)

    @app.exception_handler(ControlError)
    async def unavailable(request, exc):
        code = exc.status if exc.status in (400, 404, 409, 413) else 503
        return JSONResponse(
            {
                "detail": {404: "Lesson unavailable", 409: "Conflicting request"}.get(
                    code, "Request unavailable"
                )
            },
            status_code=code,
        )

    @app.middleware("http")
    async def protect(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path == "/" or request.url.path.startswith(("/watch/", "/open/")):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; media-src 'self' blob:; img-src 'self' data:; "
                "style-src 'self' 'unsafe-inline'; worker-src 'self'; form-action 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
            )
        return response

    def auth(request: Request):
        if "authorization" not in request.headers and COOKIE in request.cookies:
            return accounts.user(request)["id"]
        bearer = request.headers.get("authorization", "")
        for token in tokens:
            if secrets.compare_digest(bearer.encode(), ("Bearer " + token).encode()):
                return hashlib.sha256(token.encode()).hexdigest()
        raise HTTPException(401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"})

    def viewer(request: Request, job: str):
        if "authorization" in request.headers:
            return auth(request)
        if COOKIE in request.cookies and "chalk_" + job not in request.cookies:
            return accounts.user(request)["id"]
        owner, allow = passes.get(request.cookies.get("chalk_" + job), ticket=False)
        if job != allow:
            raise HTTPException(404)
        return owner

    @app.post("/v1/session", status_code=204)
    def login(request: Request, response: Response, credentials: SignIn):
        accounts.login(request, response, credentials)

    @app.delete("/v1/session", status_code=204)
    def logout(request: Request, response: Response):
        accounts.logout(request, response)

    @app.get("/v1/session")
    def session(request: Request):
        user = accounts.user(request)
        return {
            "user": user,
            "config": catalog(env.get("CHALK_ENABLE_PAID") == "1"),
            "settings": preferences(user["id"]),
        }

    @app.get("/v1/settings")
    def preferences(owner: str = Depends(auth)):
        return service.call("preferences", owner=owner) or Preferences().model_dump()

    @app.put("/v1/settings")
    def save(prefs: Preferences, owner: str = Depends(auth)):
        return service.call("savePreferences", owner=owner, **prefs.model_dump())

    @app.get("/v1/jobs")
    def library(cursor: str | None = None, owner: str = Depends(auth)):
        return service.call("library", owner=owner, cursor=cursor)

    def submit(owner, key, kind, data, mime, **metadata):
        source = service.upload(data, mime)
        return service.call("create", owner=owner, key=key, kind=kind, source=source, **metadata)

    @app.post("/v1/jobs/render", status_code=202)
    async def render(request: Request, key: Key, owner: str = Depends(auth)):
        if request.headers.get("content-type", "").split(";")[0] != "application/zip":
            raise HTTPException(415, "Send a private Chalk ZIP.")
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_FILE:
                raise HTTPException(413)
            data.extend(chunk)
        if not data.startswith(b"PK\x03\x04"):
            raise HTTPException(400, "Expected a lesson ZIP.")
        return await run_in_threadpool(submit, owner, key, "render", bytes(data), "application/zip")

    @app.post("/v1/jobs/generate", status_code=202)
    def generate(brief: Generation, key: Key, owner: str = Depends(auth)):
        if env.get("CHALK_ENABLE_PAID") != "1":
            raise HTTPException(403, "New provider requests are disabled.")
        data = brief.model_dump()
        return submit(owner, key, "generate", _encode(data), "application/json", details=data)

    @app.post("/v1/jobs/{job}/resume", status_code=202)
    def resume(job: str, key: Key, owner: str = Depends(auth)):
        return service.call("resume", owner=owner, id=job, key=key)

    @app.get("/v1/jobs/{job}")
    def status(job: str, owner: str = Depends(viewer)):
        return service.call("status", id=job, owner=owner)

    @app.delete("/v1/jobs/{job}")
    def cancel(job: str, owner: str = Depends(auth)):
        return service.call("cancel", id=job, owner=owner)

    @app.post("/v1/jobs/{job}/tickets")
    def ticket(job: str, owner: str = Depends(auth)):
        if status(job, owner)["status"] == "cancelled":
            raise HTTPException(410)
        return {"path": "/open/" + passes.issue(owner, job, ticket=True)}

    @app.get("/open/{ticket}", include_in_schema=False)
    def redeem(request: Request, ticket: str):
        owner, job = passes.get(ticket, ticket=True)
        response = RedirectResponse("/watch/" + job, status_code=303)
        response.set_cookie(
            "chalk_" + job,
            passes.issue(owner, job, ticket=False),
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="strict",
            max_age=3600,
        )
        return response

    @app.get("/watch/{job}", include_in_schema=False)
    def watch(job: str, owner: str = Depends(viewer)):
        if status(job, owner)["status"] == "cancelled":
            raise HTTPException(410)
        return FileResponse(PLAYER / "index.html", media_type="text/html")

    @app.get("/player/{asset}", include_in_schema=False)
    def static(asset: str):
        if asset not in {"hls.min.js", "player.js", "style.css"}:
            raise HTTPException(404)
        return FileResponse(
            HLS if asset == "hls.min.js" else PLAYER / asset,
            media_type="text/css" if asset.endswith(".css") else "text/javascript",
        )

    @app.get("/v1/jobs/{job}/index.m3u8")
    def manifest(job: str, owner: str = Depends(viewer)):
        return Response(playlist(status(job, owner)), media_type="application/vnd.apple.mpegurl")

    @app.head("/v1/jobs/{job}/segments/{index}.ts", include_in_schema=False)
    @app.get("/v1/jobs/{job}/segments/{index}.ts")
    def segment(job: str, index: int, owner: str = Depends(viewer)):
        if index < 0:
            raise HTTPException(404)
        file = service.call("file", id=job, owner=owner, index=index)
        return Response(b"".join(service.chunks(file)), media_type="video/mp2t")

    @app.get("/v1/jobs/{job}/poster.jpg", include_in_schema=False)
    def poster(job: str, owner: str = Depends(viewer)):
        image = service.call("file", id=job, owner=owner, index=-3)
        return Response(b"".join(service.chunks(image)), media_type="image/jpeg")

    @app.head("/v1/jobs/{job}/lesson.mp4", include_in_schema=False)
    @app.get("/v1/jobs/{job}/lesson.mp4")
    def download(job: str, owner: str = Depends(viewer)):
        file = service.call("file", id=job, owner=owner, index=-1)
        return movies.response(file)

    # Only expose Vite's output. Never mount the source checkout or provider files.
    if (STUDIO / "index.html").is_file():
        app.mount("/", StaticFiles(directory=STUDIO, html=True), name="studio")

    return app
