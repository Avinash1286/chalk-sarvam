"""A warm worker claims leased jobs. Only explicit generation jobs call providers."""

import argparse
import json
import secrets
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread

import cv2
import httpx
from dotenv import dotenv_values

from .assets import build
from .bundle import unpack
from .control import Control, ControlError, settings
from .lesson import LessonRequest
from .render import render
from .run import RunError, submit


@contextmanager
def renewing(service, lease):
    stop = Event()
    lost = Event()

    def beat():
        while not stop.wait(9):
            try:
                service.call("heartbeat", **lease)
            except ControlError:
                lost.set()
                return

    thread = Thread(target=beat, daemon=True)
    thread.start()

    def check():
        if lost.is_set():
            raise ControlError(409)

    try:
        yield check
    finally:
        stop.set()
        thread.join()


def generate(env, raw, root, run_id, check):
    if env.get("CHALK_ENABLE_PAID") != "1":
        raise RunError("Provider requests are disabled.")
    credentials = {**dotenv_values(".env", encoding="utf-8-sig", interpolate=False), **env}
    sarvam = credentials.get("SARVAM_API_KEY")
    pruna = credentials.get("PRUNA_API_KEY")
    if not sarvam or not pruna:
        raise RunError("Provider credentials required.")
    brief = LessonRequest.model_validate_json(raw)
    # Abort subsequent network operations if cancellation invalidates our lease.
    with httpx.Client(
        trust_env=False,
        timeout=httpx.Timeout(180, connect=15),
        event_hooks={"request": [lambda request: check()]},
    ) as client:
        submit(brief, key=sarvam, root=root, run_id=run_id, client=client)
        check()
        build(root=root, run_id=run_id, client=client, sarvam_key=sarvam, pruna_key=pruna)


def process(service, job, env, threads=2):
    lease = {"id": job["id"], "lease": job["lease"]}
    reason = "source_invalid"
    try:
        with renewing(service, lease) as check, TemporaryDirectory() as scratch:
            raw = b"".join(service.chunks(job["source"]))
            check()
            run_id = "lesson"
            root = Path(scratch)
            if job["kind"] == "generate":
                reason = "generation_failed"
                # Keep paid receipts across restarts. Never reuse a partial provider run.
                root = Path("runs")
                run_id = "generated-" + job["id"]
                generate(env, raw, root, run_id, check)
                review = None
            else:
                review = unpack(raw, root / run_id)
            del raw
            run = root / run_id
            meta = json.loads((run / "assets" / "manifest.json").read_bytes())
            service.call(
                "start", **lease, totalSeconds=meta["duration_samples"] / meta["sample_rate"]
            )
            reason = "render_failed"
            # One ordered publisher can overlap network time with encoding. At
            # most two unpublished segments are held. Back pressure bounds RAM.
            with ThreadPoolExecutor(max_workers=1) as publisher:
                pending = deque()

                def send(index, data, duration):
                    check()
                    file = service.upload(data, "video/mp2t")
                    service.call("segment", **lease, index=index, duration=duration, file=file)

                def queue(index, data, duration):
                    check()
                    if len(pending) >= 2:
                        pending.popleft().result()
                    pending.append(publisher.submit(send, index, data, duration))

                render(
                    root=root, run_id=run_id, review_path=review, threads=threads, on_segment=queue
                )
                for sent in pending:
                    sent.result()
            check()
            reason = "storage_failed"
            final = service.upload((run / "lesson.mp4").read_bytes(), "video/mp4")
            service.call("finish", **lease, file=final)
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
    service = Control(env, "worker")
    name = secrets.token_hex(12)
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
        service.close()


if __name__ == "__main__":
    raise SystemExit(main())
