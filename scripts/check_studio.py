"""Run Studio in installed Chrome against a dedicated, idle local Convex queue."""

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from typing import get_args

import httpx

from chalk.accounts import provision
from chalk.control import settings
from chalk.languages import DEFAULT_LANGUAGE, LANGUAGES
from chalk.lesson import Duration, LessonRequest


def microphone(source: Path, destination: Path) -> int:
    """Stage a single test utterance. Leave time for Chrome to connect the recorder."""
    with wave.open(str(source), "rb") as wav:
        frames = wav.getnframes()
        rate = wav.getframerate()
        if (
            wav.getnchannels() != 1
            or wav.getsampwidth() != 2
            or not 8000 <= rate <= 48000
            or not 0 < frames <= rate * 22
        ):
            raise ValueError
        pcm = wav.readframes(frames)
        if len(pcm) != frames * 2 or not any(pcm):
            raise ValueError
    with wave.open(str(destination), "wb") as output:
        output.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        # The device starts playing before the browser has connected its worklet.
        output.writeframes(bytes(2 * rate) + pcm)
    return round(1000 * frames / rate) + 1500  # One second before speech, 500 ms after.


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
        help="Spend credits on each typed topic or one dictated prompt, even if previously saved.",
    )
    parser.add_argument(
        "--topic",
        action="append",
        help="A fresh lesson prompt, or optional expected transcript with --voice-input.",
    )
    parser.add_argument(
        "--language",
        choices=LANGUAGES,
        help="Lesson and dictation language code for --fresh (default en-IN).",
    )
    parser.add_argument(
        "--voice-input",
        type=Path,
        help="Dictate one --fresh topic with a mono PCM16 WAV (up to 22 seconds).",
    )
    parser.add_argument(
        "--seconds",
        type=int,
        choices=get_args(Duration.__value__),
        help="Fresh lesson length (default 30).",
    )
    args = parser.parse_args()
    if args.mode == "fresh" and not (args.topic or args.voice_input):
        parser.error("--fresh requires --topic or --voice-input")
    if args.mode != "fresh" and (args.topic or args.seconds or args.language or args.voice_input):
        parser.error("--topic, --seconds, --language and --voice-input require --fresh")
    if args.voice_input and len(args.topic or []) > 1:
        parser.error("--voice-input accepts only one optional reference transcript")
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
        capture = Path(temp) / "capture.wav"
        source = args.voice_input
        if args.mode == "offline":
            from tests.studio_worker import LESSONS, question_wav
            from tests.test_pdf_notes import digital_pdf

            (Path(temp) / "notes.pdf").write_bytes(
                digital_pdf(
                    "A square can be divided into four equal parts by halving it twice.",
                    "One of four equal pieces represents one quarter of the original square.",
                )
            )
            topics = list(LESSONS)
            source = Path(temp) / "question.wav"
            source.write_bytes(question_wav())
        elif source and not topics:
            topics = [None]  # Dictation provides the prompt.
        try:
            capture_ms = microphone(source, capture) if source else 0
        except (ValueError, RuntimeError, OSError, wave.Error, EOFError):
            parser.error("Use a nonempty mono PCM16 WAV, 8-48 kHz, up to 22 seconds.")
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
        if args.mode == "offline":
            # Exercise the gated Studio controls. The browser intercepts tutor
            # turns and this ephemeral gateway cannot authorize a live worker.
            local.update(CHALK_ENABLE_LIVE="1", CHALK_LIVE_SECRET=secrets.token_urlsafe(32))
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
                    "CHECK_NOTES": str(Path(temp) / "notes.pdf"),
                    "CHECK_PASSWORD": password,
                    "CHECK_ORIGIN": base,
                    "CHECK_MODE": args.mode,
                    "CHECK_TOPICS": json.dumps(topics),
                    "CHECK_SECONDS": str(seconds),
                    "CHECK_LANGUAGE": args.language or DEFAULT_LANGUAGE,
                    "CHECK_VOICE_FILE": str(capture) if capture_ms else "",
                    "CHECK_VOICE_MS": str(capture_ms),
                },
            )
            return result.returncode
        finally:
            for child in reversed(processes):
                child.terminate()
                child.wait(timeout=15)


if __name__ == "__main__":
    raise SystemExit(main())
