"""Run Studio in installed Chrome against a dedicated, idle local Convex queue."""

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from typing import get_args

import httpx

from chalk.accounts import provision
from chalk.control import settings
from chalk.lesson import Duration, LessonRequest


def worker_messages(stream):
    # Keep draining the pipe. Only forward the worker's own sanitized error summaries.
    for line in stream:
        if line.startswith("Worker stopped at "):
            print(line.rstrip(), file=sys.stderr, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    parser.set_defaults(mode="offline")
    mode.add_argument(
        "--saved",
        dest="mode",
        action="store_const",
        const="saved",
        help="Require both live topics, with spending disabled.",
    )
    mode.add_argument(
        "--live",
        dest="mode",
        action="store_const",
        const="live",
        help="Use two short lessons, spending credits for missing lessons.",
    )
    mode.add_argument(
        "--fresh",
        dest="mode",
        action="store_const",
        const="fresh",
        help="Spend credits on one new lesson per --topic, even if matching lessons already exist.",
    )
    parser.add_argument(
        "--topic", action="append", help="A lesson prompt. Repeat for each fresh lesson."
    )
    parser.add_argument(
        "--seconds",
        type=int,
        choices=get_args(Duration.__value__),
        help="Fresh lesson length (default 30).",
    )
    args = parser.parse_args()
    if args.mode == "fresh" and not args.topic:
        parser.error("--fresh requires one or more --topic arguments")
    if args.mode != "fresh" and (args.topic or args.seconds):
        parser.error("--topic and --seconds require --fresh")
    seconds = args.seconds or 30
    try:
        topics = [
            LessonRequest(topic=t.replace("\r\n", "\n").replace("\r", "\n"), seconds=seconds).topic
            for t in args.topic or []
        ]
    except ValueError:
        parser.error("Each topic must contain 8-2000 characters of text.")
    env = settings()
    if (
        env.get("CHALK_CONVEX_SITE") != "http://127.0.0.1:3291"
        or env.get("CHALK_CONVEX_URL") != "http://127.0.0.1:3290"
    ):
        raise SystemExit("Use a dedicated local backend with no other workers.")
    if not Path("studio/dist/index.html").is_file():
        raise SystemExit("Run npm run build first.")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    base = "http://127.0.0.1:" + port
    password = secrets.token_urlsafe(32)
    with TemporaryDirectory() as temp:
        provision(
            Path(temp),
            "Student",
            password,
            cli_token=env["CHALK_API_TOKEN"] if args.mode != "offline" else None,
        )
        provision(Path(temp), "Visitor", password)
        # Only this short-lived gateway accepts the two temporary logins.
        local = {
            **os.environ,
            "CHALK_ACCOUNTS": temp,
            "CHALK_ENABLE_PAID": "0" if args.mode == "saved" else "1",
        }
        local.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
        processes = []
        try:
            processes.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "chalk.gateway:create_app",
                        "--factory",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        port,
                        "--no-access-log",
                        "--no-proxy-headers",
                    ],
                    env=local,
                )
            )
            with httpx.Client(base_url=base, trust_env=False) as client:
                for _ in range(100):
                    if processes[0].poll() is not None:
                        raise SystemExit("Gateway stopped.")
                    try:
                        if client.get("/").status_code == 200:
                            break
                    except httpx.ConnectError:
                        pass
                    time.sleep(0.15)
                else:
                    raise SystemExit("Gateway unavailable.")
            worker = "chalk.worker" if args.mode != "offline" else "tests.studio_worker"
            task = subprocess.Popen(
                [sys.executable, "-m", worker], env=local, stdout=subprocess.PIPE, text=True
            )
            processes.append(task)
            if not any(line.strip() == "Worker ready." for line in task.stdout):
                raise SystemExit("Worker failed to start.")
            Thread(target=worker_messages, args=(task.stdout,), daemon=True).start()
            print("Worker ready. Opening Chrome.", flush=True)
            result = subprocess.run(
                ["node", "scripts/studio.mjs"],
                env={
                    **os.environ,
                    "CHECK_PASSWORD": password,
                    "CHECK_ORIGIN": base,
                    "CHECK_MODE": args.mode,
                    "CHECK_TOPICS": json.dumps(topics),
                    "CHECK_SECONDS": str(seconds),
                },
            )
            return result.returncode
        finally:
            for child in reversed(processes):
                child.terminate()
                child.wait(timeout=15)


if __name__ == "__main__":
    raise SystemExit(main())
