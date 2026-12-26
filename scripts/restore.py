"""Attach a verified local lesson to its failed generation, leaving resume to the owner."""

import argparse
import json
import re
from pathlib import Path

from chalk.assets import _load
from chalk.bundle import pack
from chalk.control import Control, ControlError, settings, sha
from chalk.options import Generation
from chalk.paid import digest
from chalk.run import RunError, _encode


def restore(worker, job_id: str):
    if not re.fullmatch(r"[a-z0-9]{32}", job_id):
        raise RunError("Expected a Convex job ID.")
    run = Path("runs") / f"generated-{job_id}"
    archive = pack(run)
    brief, _ = _load(run)
    title = json.loads((run / "plan.json").read_bytes())["title"]
    saved = json.loads((run / "assets/manifest.json").read_bytes())["settings"]
    if saved["plan_sha256"] != digest((run / "directors.json").read_bytes()) or (
        saved["pace"] != brief.pace
    ):
        raise RunError("The saved boards and lesson request do not match.")
    request = Generation(**brief.model_dump(), voice=saved["voice"], quality=saved["quality"])
    worker.call(
        "restore",
        id=job_id,
        sourceSha256=sha(_encode(request.model_dump())),
        title=title,
        checkpoint=worker.upload(archive, "application/zip"),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("job_id")
    args = cli.parse_args()
    worker = Control(settings(), "worker")
    try:
        restore(worker, args.job_id)
    except ControlError as exc:
        raise SystemExit(
            f"Recovery unavailable ({exc.status}). Check the job before retrying."
        ) from None
    except (RunError, OSError, ValueError, TypeError, KeyError):
        raise SystemExit("Expected a valid job ID and a complete, matching local lesson.") from None
    finally:
        worker.close()
    print("Checkpoint saved. The owner can now resume this lesson in Studio.")
