"""Run from the repo root with python -m chalk."""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import get_args

import httpx
from dotenv import dotenv_values
from pydantic import ValidationError

from .lesson import Duration, LessonRequest, Pace
from .run import RunError, submit
from .sarvam import MODEL, request_body


def main(args: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description="Plan an English whiteboard lesson with Sarvam 105B.")
    cli.add_argument("command", choices=["preview", "plan"], help="Only plan uses API credits.")
    cli.add_argument("--topic", help="Omit to read the topic from standard input.")
    cli.add_argument("--seconds", type=int, choices=get_args(Duration.__value__), default=180)
    cli.add_argument("--pace", choices=get_args(Pace.__value__), default="normal")
    cli.add_argument("--run-id", help="Required for plan. Use one ID per intended generation.")
    options = cli.parse_args(args)
    if options.command == "plan" and not options.run_id:
        cli.error("plan requires --run-id")
    try:
        request = LessonRequest(
            topic=options.topic if options.topic is not None else sys.stdin.read(),
            seconds=options.seconds,
            pace=options.pace,
        )
        summary = {
            "model": MODEL,
            "seconds": request.seconds,
            "scenes": request.scene_count,
            "target_words": request.target_words,
        }
        if options.command == "preview":
            summary.update(status="offline_preview", stream=request_body(request)["stream"])
        else:
            key = os.environ.get("SARVAM_API_KEY") or dotenv_values(
                Path(".env"), encoding="utf-8-sig", interpolate=False
            ).get("SARVAM_API_KEY")
            with httpx.Client(
                trust_env=False, timeout=httpx.Timeout(180.0, connect=15.0)
            ) as client:
                plan = submit(
                    request, key=key or "", root=Path("runs"), run_id=options.run_id, client=client
                )
            summary.update(status="complete", scene_words=[s.target_words for s in plan.scenes])
        print(json.dumps(summary))
        return 0
    except ValidationError:
        print("Provide a topic of 8 to 2,000 characters without control codes.", file=sys.stderr)
    except RunError as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, UnicodeError):
        print(
            "Could not read or save private run files. Inspect the run before resubmitting.",
            file=sys.stderr,
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
