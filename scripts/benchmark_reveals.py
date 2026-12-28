"""Compare two local cue policies against the same verified, immutable assets."""

import argparse
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from chalk.encode import FPS
from chalk.render import _inputs, _render_scene
from chalk.run import RunError


def activity(timing, source, frames):
    """A hold is a frame with fewer than 30 new pixels darker than 190 on any channel."""
    dark = source.min(axis=-1) < 190
    changes = np.bincount(timing[dark], minlength=frames)
    active = changes >= 30
    runs = np.diff(np.flatnonzero(np.r_[True, active, True])) - 1
    return int(active.sum()), float(max(runs) / FPS)


def _one(assets, scene, version):
    with TemporaryDirectory() as temp:
        work = Path(temp)
        started = time.perf_counter()
        renderer, summary, *_ = _render_scene(
            assets, scene, work, work / "cache", None, "", None, reveal_version=version
        )
        seconds = time.perf_counter() - started
        checks = summary["checks"]
        events = {e["region_id"]: e for e in summary["events"]}
        labels = [p for p in summary["parts"] if p["kind"] == "text"]
        for label in labels:
            event = events[label["id"]]
            values = renderer.timing[renderer.masks[label["id"]]]
            if event["action"] != "show" or not np.all(values == event["start_frame"]):
                raise RunError("Text was drawn progressively.")
        frames = summary["frame_count"]
        active, gap = activity(renderer.timing, renderer.source, frames)
        return dict(
            frames=frames,
            active=active,
            gap=gap,
            missing=len(summary["unlocated_words"]),
            seconds=seconds,
            final=checks["source_frame_sha256"],
            offset=summary["heading_offset_output_px"],
        )


def _summarize(records):
    gaps = [r["gap"] for r in records]
    frames = sum(r["frames"] for r in records)
    return dict(
        frames=frames,
        activeFramePercent=round(100 * sum(r["active"] for r in records) / frames, 2),
        medianLongestHoldSeconds=float(np.median(gaps)),
        p90LongestHoldSeconds=round(float(np.percentile(gaps, 90)), 3),
        longestHoldSeconds=max(gaps),
        holdsAtLeastSixSeconds=sum(gap >= 6 for gap in gaps),
        headingsOverOnePixelOffCenter=sum(
            r["offset"] is not None and abs(r["offset"]) > 1 for r in records
        ),
        missingPlannedLabels=sum(r["missing"] for r in records),
        medianSetupSeconds=round(float(np.median([r["seconds"] for r in records])), 3),
    )


def compare(runs):
    seen = set()
    results = {1: [], 2: []}
    for folder in runs:
        assets = folder / "assets"
        for scene in _inputs(assets)["scenes"]:
            image = scene["sha256"]["image/board.png"]
            if image in seen:
                continue
            seen.add(image)
            # Alternate which version pays the first setup cost.
            for version in (1, 2) if len(seen) % 2 else (2, 1):
                results[version].append(_one(assets, scene, version))
            a, b = results[1][-1], results[2][-1]
            if a["final"] != b["final"] or a["frames"] != b["frames"]:
                raise RunError("Final pixels or scene duration changed.")
    if not seen:
        raise RunError("No complete lessons to inspect.")
    return dict(
        distinctBoards=len(seen), classic=_summarize(results[1]), layered=_summarize(results[2])
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "runs",
        nargs="+",
        type=Path,
        help="Completed run folders, each with an assets/manifest.json",
    )
    args = parser.parse_args()
    print(json.dumps(compare(args.runs), indent=2))
