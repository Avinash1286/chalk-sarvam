"""A warm worker claims leased jobs. Only explicit generation jobs call providers."""

import argparse
import json
import secrets
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread

import cv2
import httpx
from dotenv import dotenv_values
from PIL import Image

from .assets import build
from .bundle import pack, unpack
from .control import Control, ControlError, settings
from .dictation import start_dictation
from .document_worker import process_document
from .encode import GOP
from .options import Generation
from .path_worker import process_path
from .render import render
from .run import RunError, submit

_PAID_LEASE_AGE = 0.25


@contextmanager
def renewing(service, lease):
    stop = Event()
    lost = Event()
    lock = Lock()
    renewed = float("-inf")

    def check(*, max_age=None):
        nonlocal renewed
        # Share one lease proof across a burst of concurrent scene requests.
        # Rendering and publication only need the local cancellation flag.
        if max_age is not None:
            with lock:
                if not lost.is_set() and time.monotonic() - renewed >= max_age:
                    try:
                        service.call("heartbeat", **lease)
                    except ControlError:
                        lost.set()
                        raise
                    renewed = time.monotonic()
        if lost.is_set():
            raise ControlError(409)

    def beat():
        while not stop.wait(9):
            try:
                check(max_age=_PAID_LEASE_AGE)
            except ControlError:
                return

    thread = Thread(target=beat, daemon=True)
    thread.start()

    try:
        yield check
    finally:
        stop.set()
        thread.join()


def generate(env, raw, root, run_id, check, start_stream):
    if env.get("CHALK_ENABLE_PAID") != "1":
        raise RunError("Provider requests are disabled.")
    credentials = {**dotenv_values(".env", encoding="utf-8-sig", interpolate=False), **env}
    sarvam = credentials.get("SARVAM_API_KEY")
    pruna = credentials.get("PRUNA_API_KEY")
    if not sarvam or not pruna:
        raise RunError("Provider credentials required.")
    options = Generation.model_validate_json(raw)
    brief = options.planner_request()

    def before_request(request):
        # Stop new charges promptly. Status and delivery GETs can share a
        # longer window while already accepted predictions are still running.
        check(max_age=_PAID_LEASE_AGE if request.method == "POST" else 1)

    with httpx.Client(
        trust_env=False,
        timeout=httpx.Timeout(180, connect=15),
        event_hooks={"request": [before_request]},
    ) as client:
        check(max_age=0)
        plan = submit(
            brief,
            key=sarvam,
            root=root,
            run_id=run_id,
            client=client,
            check=lambda: check(max_age=_PAID_LEASE_AGE),
        )
        check(max_age=0)
        build(
            root=root,
            run_id=run_id,
            client=client,
            sarvam_key=sarvam,
            pruna_key=pruna,
            voice=options.voice,
            quality=options.quality,
            opening=lambda clock, slots: start_stream(
                plan.title, {**clock, "settings": {"language": options.language}}, slots
            ),
        )
        return plan.title


def poster(run: Path) -> bytes:
    # Use a complete board for the gallery, avoiding a seek into a mostly blank opening.
    with Image.open(run / "assets/s01/image/board.png") as image:
        image.thumbnail((640, 360), Image.Resampling.LANCZOS)
        target = BytesIO()
        image.convert("RGB").save(target, format="JPEG", quality=87)
        return target.getvalue()


@contextmanager
def _publisher(service, lease, check):
    # A single ordered publisher overlaps transfers and encoding. Keep
    # at most two unpublished segments in memory, even on slow connections.
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="publish") as pool:
        pending = deque()

        scenes = {}

        def on_scene(start_frame, cue_map):
            scenes.setdefault(start_frame // GOP, []).append(cue_map)

        def send(index, data, duration, maps):
            check()
            file = service.upload(data, "video/mp2t")
            # Keep even unusually dense imported scenes under the 128 KiB
            # control transport limit. Playback can proceed without a map.
            extra = {}
            if maps and len(json.dumps(maps, ensure_ascii=False).encode()) <= 120 * 1024:
                extra["cueMaps"] = maps
            service.call("segment", **lease, index=index, duration=duration, file=file, **extra)

        def queue(index, data, duration):
            check()
            if len(pending) >= 2:
                pending.popleft().result()
            pending.append(pool.submit(send, index, data, duration, scenes.pop(index, [])))

        yield queue, on_scene
        for sent in pending:
            sent.result()


def process(service, job, env, threads=2):
    lease = {"id": job["id"], "lease": job["lease"]}
    reason = "source_invalid"
    try:
        with renewing(service, lease) as check, TemporaryDirectory() as scratch:
            raw = b"".join(service.chunks(job["source"]))
            check()
            fresh = job["kind"] == "generate" and not job.get("checkpoint")
            run_id = "generated-" + job["id"] if fresh else "lesson"
            root = Path("runs") if fresh else Path(scratch)
            run = root / run_id

            def announce(title, meta, **extra):
                check()
                if fresh and (run / "plan.json").is_file():
                    scenes = json.loads((run / "plan.json").read_bytes())["scenes"]
                    if scenes and scenes[0].get("source_ids"):
                        extra["sourceIds"] = [s["source_ids"] for s in scenes]
                service.call(
                    "start",
                    **lease,
                    **extra,
                    totalSeconds=meta["duration_samples"] / meta["sample_rate"],
                    title=title,
                    sceneEnds=[s["end_sample"] / meta["sample_rate"] for s in meta["scenes"]],
                )

            with (
                _publisher(service, lease, check) as (queue, on_scene),
                ThreadPoolExecutor(max_workers=1, thread_name_prefix="preview") as preview,
            ):
                video = None

                def start_stream(title, clock, slots):
                    nonlocal video
                    announce(title, clock)
                    video = preview.submit(
                        render,
                        root=root,
                        run_id=run_id,
                        threads=threads,
                        live=(clock, slots),
                        on_segment=queue,
                        on_scene=on_scene,
                    )

                if fresh:
                    # A clock alone is never evidence it is safe to repeat a paid request.
                    if job.get("attempt", 1) != 1:
                        raise RunError("Restore a verified generation checkpoint before resume.")
                    reason = "generation_failed"
                    title = generate(env, raw, root, run_id, check, start_stream)
                    check(max_age=1)
                    reason = "storage_failed"
                    # Checkpoint as soon as the last asset commits, even if the
                    # renderer failed. A replacement can then replay without spending.
                    checkpoint = service.upload(pack(run), "application/zip")
                    meta = json.loads((run / "assets" / "manifest.json").read_bytes())
                    announce(title, meta, checkpoint=checkpoint)
                    reason = "render_failed"
                    if video is None:
                        raise RunError("Missing preview timeline.")
                    video.result()
                else:
                    review = unpack(raw, run)
                    del raw
                    if job.get("checkpoint"):
                        title = job["title"]
                    else:
                        first = json.loads((run / "assets/s01/director.json").read_bytes())
                        title = (
                            str(first.get("heading", {}).get("text", ""))[:100] or "Saved lesson"
                        )
                    meta = json.loads((run / "assets" / "manifest.json").read_bytes())
                    announce(title, meta)
                    reason = "render_failed"
                    render(
                        root=root,
                        run_id=run_id,
                        review_path=review,
                        threads=threads,
                        on_segment=queue,
                        on_scene=on_scene,
                    )
            check()
            reason = "storage_failed"
            final = service.upload((run / "lesson.mp4").read_bytes(), "video/mp4")
            preview = None
            with suppress(ControlError, OSError):
                preview = service.upload(poster(run), "image/jpeg")
            service.call("finish", **lease, file=final, **({"poster": preview} if preview else {}))
            return True
    except ControlError as exc:
        # Stale leases cannot change newer results. On transport loss let the
        # durable watchdog fence us and requeue only a replayable render.
        if exc.status in (409, 503):
            return False
        reason = "storage_failed"
    except Exception as exc:
        # Provider exceptions can carry private URLs or the original prompt.
        print(f"Worker stopped at {reason} ({type(exc).__name__})", flush=True)
    with suppress(ControlError):
        service.call("fail", **lease, error=reason)
    return False


def start_analysis(service, env, operation, process_claim, *, transport=None):
    """Keep each private Sarvam-only queue independent of video and dictation work."""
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
                claim = service.call(operation)
                if claim:
                    process_claim(service, claim, key, transport=transport)
                else:
                    stop.wait(1)
            except ControlError:
                stop.wait(2)

    thread = Thread(target=listen, name=operation, daemon=True)
    thread.start()

    def shutdown():
        stop.set()
        thread.join()

    return shutdown


def main():
    cli = argparse.ArgumentParser(description="Process private Chalk jobs.")
    cli.add_argument("--once", action="store_true", help="Exit after one job.")
    cli.add_argument("--threads", type=int, default=2)
    args = cli.parse_args()
    if args.threads < 1:
        cli.error("Use a positive thread count.")
    env = settings()
    # Independent region tracers already run in parallel.
    cv2.setNumThreads(1)
    from .lettering import _reader

    _reader()  # Preload the recognizer once, before the first lease.
    service = Control(env, "worker")
    name = secrets.token_hex(12)
    stop_dictation = start_dictation(service, env)
    stop_documents = start_analysis(service, env, "claimDocument", process_document)
    stop_paths = start_analysis(service, env, "claimPath", process_path)
    print("Worker ready.", flush=True)
    try:
        while True:
            try:
                job = service.call("claim", worker=name)
            except ControlError as exc:
                if exc.status in (401, 403):
                    raise SystemExit("Check the worker secret.") from None
                time.sleep(2)
                continue
            if not job:
                time.sleep(0.5)
                continue
            ok = process(service, job, env, args.threads)
            print("Verified movie published." if ok else "Job did not finish.", flush=True)
            if args.once:
                return 0 if ok else 1
    except KeyboardInterrupt:
        return 0
    finally:
        stop_paths()
        stop_documents()
        stop_dictation()
        service.close()


if __name__ == "__main__":
    raise SystemExit(main())
