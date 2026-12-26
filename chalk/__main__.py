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

from .assets import build
from .lesson import Duration, LessonRequest, Pace
from .run import RunError, submit
from .sarvam import MODEL, request_body
from .speech import DEFAULT_VOICE


def _credentials() -> tuple[str, str]:
    values = dotenv_values(Path(".env"), encoding="utf-8-sig", interpolate=False)

    def lookup(name: str) -> str:
        return os.environ.get(name) or values.get(name) or ""

    return lookup("SARVAM_API_KEY"), lookup("PRUNA_API_KEY")


def _options(args: list[str] | None) -> argparse.Namespace:
    cli = argparse.ArgumentParser(description="Create an English whiteboard lesson.")
    commands = cli.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("preview", "Offline word allocation"),
        ("plan", "Generate a paid plan with Sarvam"),
    ):
        parser = commands.add_parser(name, help=help_text)
        parser.add_argument("--topic", help="Omit to read from standard input.")
        parser.add_argument(
            "--seconds", type=int, choices=get_args(Duration.__value__), default=180
        )
        parser.add_argument("--pace", choices=get_args(Pace.__value__), default="normal")
        if name == "plan":
            parser.add_argument("--run-id", required=True, help="New private lesson ID.")
    assets = commands.add_parser(
        "assets", help="Produce drawings, narration and word timing from a paid plan"
    )
    assets.add_argument("--run-id", required=True, help="Existing private plan ID.")
    assets.add_argument("--voice", default=DEFAULT_VOICE, help="Bulbul v4 Flash English persona")
    assets.add_argument("--quality", choices=("high", "medium"), default="high")
    assets.add_argument("--workers", type=int, default=6, help="Parallel scenes per operation")
    return cli.parse_args(args)


def _assets(options: argparse.Namespace) -> dict:
    sarvam, pruna = _credentials()
    with httpx.Client(trust_env=False, timeout=httpx.Timeout(180.0, connect=15.0)) as client:
        manifest = build(
            root=Path("runs"),
            run_id=options.run_id,
            client=client,
            sarvam_key=sarvam,
            pruna_key=pruna,
            voice=options.voice,
            quality=options.quality,
            workers=options.workers,
        )
    return {
        "status": "assets_complete",
        "scenes": len(manifest["scenes"]),
        "seconds": round(manifest["duration_samples"] / manifest["sample_rate"], 3),
        "words": sum(s["word_count"] for s in manifest["scenes"]),
        "scene_coverage": [round(s["coverage"], 4) for s in manifest["scenes"]],
    }


def main(args: list[str] | None = None) -> int:
    options = _options(args)
    try:
        if options.command == "assets":
            print(json.dumps(_assets(options)))
            return 0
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
            key, _ = _credentials()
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
