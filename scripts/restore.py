"""Attach a verified local lesson to its failed generation, leaving resume to the owner."""

import argparse
import json
import re
from pathlib import Path

from chalk.assets import _load
from chalk.bundle import pack
from chalk.control import Control, ControlError, settings, sha
from chalk.languages import DEFAULT_LANGUAGE
from chalk.options import Generation
from chalk.paid import digest
from chalk.run import RunError, _encode


def _source_bytes(brief, saved, source: Path | None) -> bytes:
    if source is not None:
        raw = source.read_bytes()
        request = Generation.model_validate_json(raw)
        if (
            request.planner_request() != brief
            or request.voice != saved["voice"]
            or request.quality != saved["quality"]
        ):
            raise RunError("The original worker input does not match this lesson.")
        return raw

    # The planner receives resolved evidence, not the private document selection.
    if brief.notes is not None:
        raise RunError("For study lessons, supply the original private worker JSON with --source.")
    request = Generation(**brief.model_dump(), voice=saved["voice"], quality=saved["quality"])
    payload = request.worker_payload()
    if brief.model is None:
        # Jobs from before model selection must never inherit today's default.
        del payload["model"]
    return _encode(payload)


def restore(worker, job_id: str, *, source: Path | None = None):
    if not re.fullmatch(r"[a-z0-9]{32}", job_id):
        raise RunError("Expected a Convex job ID.")
    run = Path("runs") / f"generated-{job_id}"
    archive = pack(run)
    brief, _ = _load(run)
    title = json.loads((run / "plan.json").read_bytes())["title"]
    saved = json.loads((run / "assets/manifest.json").read_bytes())["settings"]
    if (
        saved["plan_sha256"] != digest((run / "directors.json").read_bytes())
        or saved["pace"] != brief.pace
        or saved.get("language", DEFAULT_LANGUAGE) != brief.language
    ):
        raise RunError("The saved boards and lesson request do not match.")
    worker.call(
        "restore",
        id=job_id,
        sourceSha256=sha(_source_bytes(brief, saved, source)),
        title=title,
        checkpoint=worker.upload(archive, "application/zip"),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("job_id")
    cli.add_argument(
        "--source", type=Path, help="Original private worker JSON, required for study lessons."
    )
    args = cli.parse_args()
    worker = Control(settings(), "worker")
    try:
        restore(worker, args.job_id, source=args.source)
    except ControlError as exc:
        raise SystemExit(
            f"Recovery unavailable ({exc.status}). Check the job before retrying."
        ) from None
    except RunError as exc:
        raise SystemExit(str(exc)) from None
    except (OSError, ValueError, TypeError, KeyError):
        raise SystemExit("Expected a valid job ID and a complete, matching local lesson.") from None
    finally:
        worker.close()
    print("Checkpoint saved. The owner can now resume this lesson in Studio.")
