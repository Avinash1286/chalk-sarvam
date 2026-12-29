"""Private, same-origin Studio API and progressive playback."""

import hashlib
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from .accounts import Accounts, Key, SignIn
from .cognito import Cognito
from .control import MAX_FILE, Control, ControlError, settings
from .delivery import Movies
from .dictation import install_dictation
from .documents import install_documents, material
from .languages import LANGUAGES
from .learning_agent.gateway import install_coach
from .live_context import context_at
from .live_gateway import enabled, install_live
from .live_voice import gateway_listen
from .models import MODELS
from .options import Generation, Preferences, catalog
from .paths import install_paths
from .revision import install_revision
from .run import _encode
from .sources import practice, sources
from .wake import notify_workers

STUDIO = Path(__file__).resolve().parents[1] / "studio" / "dist"
PLAYER = Path(__file__).parent / "player"
HLS = PLAYER.parents[1] / "node_modules" / "hls.js" / "dist" / "hls.min.js"
# Vite embeds a new content hash in the filename when a Studio bundle changes.
_BUNDLE = re.compile(r"/assets/[\w.-]+-[a-zA-Z0-9_-]{8}\.(?:js|mjs|css|woff2)")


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
    hosted = Cognito.configured(env)
    service = control or Control(env, "gateway")
    accounts = Accounts(env, service, realm=hosted.realm if hosted else "local")
    movies = Movies(service)

    @asynccontextmanager
    async def life(_):
        try:
            notify_workers(env)
            yield
        finally:
            service.close()
            movies.close()

    app = FastAPI(title="Chalk AI", version="0.8.0", lifespan=life)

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
        if hosted and str(request.base_url).rstrip("/") != hosted.origin:
            return Response(status_code=400, headers={"Cache-Control": "no-store"})
        response = await call_next(request)
        if request.method == "POST" and response.status_code == 202:
            notify_workers(env)
        # Reuse the whiteboard editor across visits. Never cache the entry point,
        # errors, account state, lesson media or user uploads.
        immutable = (
            request.method in {"GET", "HEAD"}
            and response.status_code == 200
            and _BUNDLE.fullmatch(request.url.path)
        )
        response.headers["Cache-Control"] = (
            "private, max-age=31536000, immutable" if immutable else "private, no-store"
        )
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path == "/" or request.url.path.startswith(("/watch/", "/open/")):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; media-src 'self' blob:; img-src 'self' data:; "
                "style-src 'self' 'unsafe-inline'; worker-src 'self'; form-action 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
            )
        return response

    def auth(request: Request):
        if "authorization" not in request.headers and accounts.cookie in request.cookies:
            return accounts.user(request)["id"]
        bearer = request.headers.get("authorization", "")
        for token in tokens:
            if secrets.compare_digest(bearer.encode(), ("Bearer " + token).encode()):
                return hashlib.sha256(token.encode()).hexdigest()
        raise HTTPException(401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"})

    install_documents(app, service, env, auth)
    install_revision(app, service, auth)
    install_coach(app, service, env, auth)
    install_dictation(app, service, env, auth)
    install_live(app, service, env, auth)
    gateway_listen(app, service, env, accounts, hosted)

    def viewer(request: Request, job: str):
        if "authorization" in request.headers:
            return auth(request)
        cookie = accounts.viewer_cookie(job)
        if accounts.cookie in request.cookies and cookie not in request.cookies:
            return accounts.user(request)["id"]
        record = accounts.lookup(request.cookies.get(cookie), "viewer")
        if not record:
            raise HTTPException(401, "Private lesson. Request a new viewing link.")
        if job != record["job"]:
            raise HTTPException(404)
        return record["owner"]

    @app.get("/v1/auth/config")
    def auth_config():
        return {"mode": "cognito" if hosted else "local"}

    if hosted:
        hosted.install(app, accounts)
    else:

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
            "config": {
                **catalog(env.get("CHALK_ENABLE_PAID") == "1"),
                "tutor_enabled": enabled(env),
            },
            "settings": preferences(user["id"]),
        }

    @app.get("/v1/settings")
    def preferences(owner: str = Depends(auth)):
        return Preferences.model_validate(
            service.call("preferences", owner=owner) or {}
        ).model_dump()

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

    def queue_generation(brief, key, owner, **metadata):
        if env.get("CHALK_ENABLE_PAID") != "1":
            raise HTTPException(403, "New provider requests are disabled.")
        if brief.model not in MODELS:
            raise HTTPException(422, "Choose an available lesson model.")
        if brief.notes is not None:
            raise HTTPException(422, "Select evidence from your own library.")
        data = brief.model_dump()
        # Bind the model to both private history and the immutable worker input.
        # English remains implicit in the worker payload for legacy readers.
        payload = brief.worker_payload()
        if brief.study:
            payload = {**payload, "notes": material(service, owner, brief).model_dump()}
        return submit(
            owner, key, "generate", _encode(payload), "application/json", details=data, **metadata
        )

    install_paths(app, service, env, auth, queue_generation)

    @app.post("/v1/jobs/generate", status_code=202)
    def generate(brief: Generation, key: Key, owner: str = Depends(auth)):
        return queue_generation(brief, key, owner)

    @app.post("/v1/jobs/{job}/resume", status_code=202)
    def resume(job: str, key: Key, owner: str = Depends(auth)):
        return service.call("resume", owner=owner, id=job, key=key)

    def status(job: str, owner: str):
        return service.call("status", id=job, owner=owner)

    @app.get("/v1/jobs/{job}")
    def job_status(request: Request, job: str, owner: str = Depends(viewer)):
        row = status(job, owner)
        if (
            "authorization" not in request.headers
            and accounts.viewer_cookie(job) in request.cookies
        ):
            row.pop("sourceIds", None)
            if row.get("details"):
                row["details"].pop("study", None)
        return row

    @app.get("/v1/jobs/{job}/sources")
    def references(job: str, owner: str = Depends(auth)):
        return sources(service, owner, job)

    @app.get("/v1/jobs/{job}/practice")
    def questions(job: str, owner: str = Depends(auth)):
        data = practice(service, owner, job)
        if enabled(env):
            data["languages"] = {code: p.native_name for code, p in LANGUAGES.items()}
        return data

    @app.get("/v1/jobs/{job}/context")
    def context(
        job: str,
        at_ms: int = Query(alias="atMs", ge=0, le=2**53 - 1),
        owner: str = Depends(auth),
    ):
        cue = {**context_at(service, owner, job, at_ms), "tutor": enabled(env)}
        if cue["tutor"]:
            cue["tutorLanguages"] = {code: p.native_name for code, p in LANGUAGES.items()}
        return cue

    @app.delete("/v1/jobs/{job}")
    def cancel(job: str, owner: str = Depends(auth)):
        return service.call("cancel", id=job, owner=owner)

    @app.post("/v1/jobs/{job}/tickets")
    def ticket(job: str, owner: str = Depends(auth)):
        if status(job, owner)["status"] == "cancelled":
            raise HTTPException(410)
        return {"path": "/open/" + accounts.issue("ticket", owner=owner, job=job)}

    @app.get("/open/{ticket}", include_in_schema=False)
    def redeem(request: Request, ticket: str):
        record = accounts.lookup(ticket, "ticket")
        if not record:
            raise HTTPException(401, "Private lesson. Request a new viewing link.")
        job = record["job"]
        response = RedirectResponse("/watch/" + job, status_code=303)
        response.set_cookie(
            accounts.viewer_cookie(job),
            accounts.issue("viewer", owner=record["owner"], job=job),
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
