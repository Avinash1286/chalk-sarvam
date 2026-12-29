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
from .languages import DEFAULT_LANGUAGE, LANGUAGES
from .lesson import Duration, LessonRequest, Pace
from .models import DEFAULT_MODEL, MODELS
from .run import RunError, submit
from .sarvam import request_body


def _credentials() -> tuple[str, str, str]:
    values = dotenv_values(Path(".env"), encoding="utf-8-sig", interpolate=False)

    def lookup(name: str) -> str:
        return os.environ.get(name) or values.get(name) or ""

    return lookup("SARVAM_API_KEY"), lookup("PRUNA_API_KEY"), lookup("CEREBRAS_API_KEY")


def _options(args: list[str] | None) -> argparse.Namespace:
    cli = argparse.ArgumentParser(description="Create a narrated whiteboard lesson.")
    commands = cli.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("preview", "Offline word allocation"),
        ("plan", "Generate a paid plan using the selected model"),
    ):
        parser = commands.add_parser(name, help=help_text)
        parser.add_argument("--topic", help="Omit to read from standard input.")
        parser.add_argument(
            "--seconds", type=int, choices=get_args(Duration.__value__), default=180
        )
        parser.add_argument("--pace", choices=get_args(Pace.__value__), default="normal")
        parser.add_argument("--language", choices=LANGUAGES, default=DEFAULT_LANGUAGE)
        parser.add_argument("--model", choices=MODELS, default=DEFAULT_MODEL)
        if name == "plan":
            parser.add_argument("--run-id", required=True, help="New private lesson ID.")
    assets = commands.add_parser(
        "assets", help="Produce drawings, narration and word timing from a paid plan"
    )
    assets.add_argument("--run-id", required=True, help="Existing private plan ID.")
    assets.add_argument("--voice", help="Bulbul v4 Flash persona in the planned language")
    assets.add_argument("--quality", choices=("high", "medium"), default="high")
    assets.add_argument("--workers", type=int, default=6, help="Parallel scenes per operation")
    movie = commands.add_parser("render", help="Trace saved boards and encode a 1080p MP4 offline")
    movie.add_argument("--run-id", required=True, help="Existing completed asset run")
    movie.add_argument("--threads", type=int, default=2, help="H.264 encoder threads")
    source = movie.add_mutually_exclusive_group()
    source.add_argument(
        "--review", type=Path, help="Reviewed assignment JSON for these exact boards"
    )
    source.add_argument(
        "--vision", action="store_true", help="Use paid Cerebras vision for graphic assignment"
    )
    return cli.parse_args(args)


def _assets(options: argparse.Namespace) -> dict:
    sarvam, pruna, cerebras = _credentials()
    with httpx.Client(trust_env=False, timeout=httpx.Timeout(180.0, connect=15.0)) as client:
        manifest = build(
            root=Path("runs"),
            run_id=options.run_id,
            client=client,
            sarvam_key=sarvam,
            cerebras_key=cerebras,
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


def _render(options: argparse.Namespace) -> dict:
    from .render import render

    kwargs = dict(root=Path("runs"), run_id=options.run_id, threads=options.threads)
    if options.vision:
        key = os.getenv("CEREBRAS_API_KEY") or dotenv_values(
            Path(".env"), encoding="utf-8-sig", interpolate=False
        ).get("CEREBRAS_API_KEY")
        with httpx.Client(trust_env=False, timeout=httpx.Timeout(180.0, connect=15.0)) as client:
            result = render(**kwargs, client=client, key=key or "")
    else:
        result = render(**kwargs, review_path=options.review)
    return dict(
        status="render_complete",
        scenes=len(result["scenes"]),
        frames=result["frames"],
        seconds=round(result["seconds"], 3),
        width=result["width"],
        height=result["height"],
        fps=result["fps"],
        unlocated_label_count=sum(len(s["unlocated_words"]) for s in result["scenes"]),
        video_sha256=result["video_sha256"],
    )


def main(args: list[str] | None = None) -> int:
    options = _options(args)
    try:
        if options.command == "render":
            print(json.dumps(_render(options)))
            return 0
        if options.command == "assets":
            print(json.dumps(_assets(options)))
            return 0
        request = LessonRequest(
            topic=options.topic if options.topic is not None else sys.stdin.read(),
            seconds=options.seconds,
            pace=options.pace,
            language=options.language,
            model=options.model,
        )
        summary = {
            "model": request.model,
            "seconds": request.seconds,
            "scenes": request.scene_count,
            "target_words": request.target_words,
        }
        if options.command == "preview":
            summary.update(status="offline_preview", stream=request_body(request)["stream"])
        else:
            key, _, cerebras = _credentials()
            with httpx.Client(
                trust_env=False, timeout=httpx.Timeout(180.0, connect=15.0)
            ) as client:
                plan = submit(
                    request,
                    key=key,
                    cerebras_key=cerebras,
                    root=Path("runs"),
                    run_id=options.run_id,
                    client=client,
                )
            summary.update(status="complete", scene_words=[s.target_words for s in plan.scenes])
        print(json.dumps(summary))
        return 0
    except ValidationError:
        print(
            "Provide a nonblank topic of up to 2,000 characters without control codes.",
            file=sys.stderr,
        )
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
