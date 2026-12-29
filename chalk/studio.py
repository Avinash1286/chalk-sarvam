"""Submit a private lesson or open a one-time viewing link from the CLI."""

import argparse
import sys
import webbrowser
from pathlib import Path

import httpx

from .control import origin, settings
from .languages import DEFAULT_LANGUAGE, LANGUAGES
from .lesson import LessonRequest
from .models import DEFAULT_MODEL, MODELS
from .run import RunError, run_directory


def main(argv=None):
    parser = argparse.ArgumentParser(description="Open your private Chalk lesson.")
    commands = parser.add_subparsers(dest="cmd", required=True)
    for name in ("export", "replay"):
        sub = commands.add_parser(name)
        sub.add_argument("--run-id", required=True)
        sub.add_argument("--reviewed", action="store_true", help="Use the saved assignment.")
        if name == "export":
            sub.add_argument("--output", required=True, type=Path)
        else:
            sub.add_argument(
                "--key", required=True, help="Reuse on retry. Change for a new render."
            )
    new = commands.add_parser("generate", help="Uses credits when enabled on the server.")
    new.add_argument("--key", required=True, help="Keep this ID for any retry.")
    new.add_argument("--seconds", type=int, default=60)
    new.add_argument("--language", choices=LANGUAGES, default=DEFAULT_LANGUAGE)
    new.add_argument("--model", choices=MODELS, default=DEFAULT_MODEL)
    commands.add_parser("watch").add_argument("job")
    args = parser.parse_args(argv)
    try:
        if args.cmd in ("export", "replay"):
            from .bundle import pack

            raw = pack(run_directory(Path("runs"), args.run_id), reviewed=args.reviewed)
            if args.cmd == "export":
                with args.output.open("xb") as out:
                    out.write(raw)
                print("Private bundle exported.")
                return 0
        env = settings()
        base = env.get("CHALK_API_URL", "http://127.0.0.1:8793").rstrip("/")
        origin(base)
        token = env["CHALK_API_TOKEN"]
        with httpx.Client(
            base_url=base,
            headers={"Authorization": "Bearer " + token},
            timeout=90,
            trust_env=False,
            follow_redirects=False,
        ) as client:
            if args.cmd == "watch":
                job = args.job
            else:
                headers = {"Idempotency-Key": args.key}
                if args.cmd == "generate":
                    print("Type the lesson question and press Enter.", file=sys.stderr)
                    brief = LessonRequest(
                        topic=input(),
                        seconds=args.seconds,
                        language=args.language,
                        model=args.model,
                    )
                    response = client.post(
                        "/v1/jobs/generate", json=brief.model_dump(), headers=headers
                    )
                else:
                    response = client.post(
                        "/v1/jobs/render",
                        content=raw,
                        headers={**headers, "Content-Type": "application/zip"},
                    )
                response.raise_for_status()
                job = response.json()["id"]
                print(f"Lesson ID {job}", flush=True)
            if not job.isalnum():
                raise ValueError
            response = client.post(f"/v1/jobs/{job}/tickets")
            response.raise_for_status()
            path = response.json()["path"]
            if not path.startswith("/open/") or not webbrowser.open(base + path):
                raise RunError("Could not open a browser. Request a fresh ticket using watch.")
        return 0
    except httpx.HTTPStatusError as error:
        print(
            f"Server returned HTTP {error.response.status_code}. Check your credentials and job key.",
            file=sys.stderr,
        )
    except RunError as error:
        print(error, file=sys.stderr)
    except (httpx.HTTPError, ValueError, KeyError, EOFError, OSError):
        print(
            "Check server configuration, lesson inputs and output path. Use a new file for export.",
            file=sys.stderr,
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
