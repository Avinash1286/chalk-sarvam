"""Read-only comparison of private lesson runs. Example from the project root:

python -B -m scripts.compare_authoring --before runs/group1 --after runs/group2 --chrome .local/logs

Each input is one run or a folder of runs. Rows follow argument order
(sorted within folders). No paths, prompts, identifiers or provider errors are emitted.
Stage elapsed times sum receipt durations, including corrections and failed calls.
Authoring sums plan, script, review, direction and design work across all scenes.
Elapsed work can overlap. Include timed failures and interpret coverage counts
alongside cache percentages, which use only tokens with reported cache details.
Opening spans use original file modification times, including scheduling and local
processing. Review offsets are in the native MP4. Check possible speech repeats and
interpolated words by ear. They are observations, never automatic edit instructions.
With parallel voice and board branches, the later branch gates rendering.
Use untouched run folders for these estimates. Chrome uses its own submission clock.
"""

import argparse
import json
from collections import Counter, defaultdict
from itertools import groupby, pairwise
from pathlib import Path
from statistics import median

from chalk.alignment import _key
from chalk.models import MODELS

AUTHOR = {"plan", "direction", "design", "script", "review"}
MEDIA = {"image", "upload", "select", "bulbul", "saaras"}
ALIASES = {
    "correction": "direction",
    "correct-script": "script",
    "image-original": "image",
    "image-edit": "image",
}


def read(path):
    return json.loads(path.read_bytes()) if path.is_file() else {}


def num(value):
    return type(value) in (int, float) and 0 <= value < float("inf")


def add_call(stats, receipt, usage, corrected):
    stats["calls"] += 1
    stats["corrections"] += int(corrected)
    stats["unfinished"] += int(receipt.get("status") != "complete")
    if num(elapsed := receipt.get("elapsed_ms")):
        stats["timed"] += 1
        stats["elapsed_ms"] += elapsed
        if corrected:
            stats["correction_ms"] += elapsed
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    if num(prompt) and num(completion):
        stats["usage_reports"] += 1
        stats["prompt"] += prompt
        stats["completion"] += completion
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
        if num(cached) and cached <= prompt:
            stats["cache_reports"] += 1
            stats["cache_reported_prompt"] += prompt
            stats["cached"] += cached


def opening_path(root, render):
    screen = root / "assets/s01"
    # A timestamp from a final receipt can be rewritten during resume. Measure
    # the initial fan-out and final branch commitments using immutable files.
    start = root / "request.json"
    launches = [*screen.glob("image*/request.json"), *screen.glob("bulbul/*/request.json")]
    manifest = screen / "manifest.json"
    board = screen / "selectors.json"
    if not board.exists():
        board = screen / "image/board.png"
    voice = screen / "timing.json"
    elapsed = {}
    last = None
    if launches and all(p.is_file() for p in (start, manifest, board, voice)):
        began, done, art, sound = (p.stat().st_mtime_ns for p in (start, manifest, board, voice))
        release = min(p.stat().st_mtime_ns for p in launches)
        if began < release < min(art, sound) <= max(art, sound) <= done:
            elapsed = {
                "author_to_release": round((release - began) / 1e6),
                "board_branch": round((art - release) / 1e6),
                "voice_branch": round((sound - release) / 1e6),
                "scene_ready": round((done - began) / 1e6),
            }
            last = "board" if art > sound else "voice" if sound > art else "tie"
    first = next((s for s in render.get("scenes", []) if s.get("id") == "s01"), {})
    for name in ("prepare", "encode"):
        if num(value := first.get(f"{name}_seconds")):
            elapsed[name] = round(1000 * value)
    return elapsed, last


def _repeated(rows):
    tokens = (_key(w["text"]) for w in rows)
    return Counter(a for a, b in pairwise(x for x in tokens if x) if a == b)


def review_offsets(root, render):
    """Give the reviewer positions, without printing scripts or inferring a defect."""
    fps = render.get("fps")
    if not num(fps) or not fps:
        return []
    offset, rows = 0, []
    for index, scene in enumerate(render.get("scenes", []), 1):
        frames = scene.get("frame_count")
        if not num(frames):
            break  # Cannot infer any following offset.
        start = round(1000 * offset / fps)
        offset += frames
        row = {"scene": index, "start_ms": start}
        events = [e["end_frame"] for e in scene.get("events", []) if num(e.get("end_frame"))]
        if events and max(events) <= frames:
            row["after_last_reveal_ms"] = round(1000 * (frames - max(events)) / fps)
        # Derive the artifact path from the expected ordinal only.
        folder = root / "assets" / f"s{index:02}"
        timing = read(folder / "timing.json")
        words, rate = timing.get("words"), timing.get("sample_rate")
        if words and num(rate) and rate:
            row["check_speech_ms"] = []
            for source, group in groupby(words, lambda w: w.get("source")):
                sequence = list(group)
                if source == "interpolated" and len(sequence) >= 2:
                    row["check_speech_ms"].append(
                        start + round(1000 * sequence[0]["start_sample"] / rate)
                    )
            observations = read(folder / "observations.json")
            if isinstance(observations, list) and observations:
                extra = _repeated(observations) - _repeated(words)
                row["possible_extra_repeats"] = extra.total()
        rows.append(row)
    return rows


def lesson(root, chrome):
    plan = read(root / "receipt.json")
    stages = defaultdict(Counter)
    opening = defaultdict(Counter)
    for file in root.rglob("receipt.json"):
        parts = file.parent.relative_to(root).parts
        name = parts[-1] if parts else "plan"
        if name.startswith("chunk-") and len(parts) >= 2:
            name = parts[-2]
        stage = ALIASES.get(name, name.removesuffix("-correction"))
        if stage not in AUTHOR | MEDIA:
            stage = "other"
        corrected = name.endswith("correction") or name in {"correct-script", "image-edit"}
        receipt = read(file)
        usage = read(file.with_name("usage.json")).get("usage") or {}
        add_call(stages[stage], receipt, usage, corrected)
        if stage in AUTHOR:
            add_call(stages["authoring"], receipt, usage, corrected)
        if stage == "plan" or "s01" in parts:
            add_call(opening[stage], receipt, usage, corrected)

    render = read(root / "render.json")
    spans, last = opening_path(root, render)
    if (root / "assets/s01/selectors.json").is_file() and "select" not in opening:
        spans["select"] = 0  # Local measurement. No remote vision receipt.
    for name, stats in opening.items():
        if stats["timed"] == stats["calls"]:
            spans[name] = stats["elapsed_ms"]
    seconds = read(root / "brief.json").get("seconds")
    model = plan.get("model")
    return {
        "model": model if model in MODELS else None,
        "target_seconds": seconds if num(seconds) else None,
        "rendered": bool(render) and (root / "lesson.mp4").is_file(),
        "stages": dict(stages),
        "first_corrections": {stage: s["corrections"] for stage, s in opening.items()},
        "first_ms": spans,
        "review": review_offsets(root, render),
        "last_branch": last,
        "chrome": chrome.get(root.name),
    }


def browser(files):
    results = {}
    for arg in files:
        for f in sorted(arg.glob("*.json")) if arg.is_dir() else [arg]:
            record = read(f)
            if not isinstance(record, dict) or not isinstance(record.get("id"), str):
                continue
            media = record.get("media") or {}
            times = {
                key: record.get(key)
                for key in ("firstPublished", "playlist", "ts", "playable", "complete")
            }
            times.update(
                {
                    key: media.get(key)
                    for key in ("audioSeen", "playing", "ended", "frames", "dropped", "resets")
                }
            )
            result = {key: value for key, value in times.items() if num(value)}
            if isinstance(waits := media.get("waitsMs"), list):
                result["waits"] = len(waits)
                if all(num(wait) for wait in waits):
                    result["wait_ms"] = sum(waits)
            results["generated-" + record["id"]] = result
    return results


def cohort(paths, chrome):
    rows = []
    seen = set()
    stages = defaultdict(Counter)
    first = Counter()
    samples = defaultdict(list)
    for path in paths:
        folders = sorted(b.parent for b in path.rglob("brief.json"))
        if not folders:
            raise ValueError("Expected a run directory.")
        for root in folders:
            if root.resolve() in seen or not (root / "receipt.json").is_file():
                continue
            seen.add(root.resolve())
            row = lesson(root, chrome)
            rows.append(row)
            for stage, stats in row["stages"].items():
                stages[stage].update(stats)
            first.update(row["first_corrections"])
            for key, value in row["first_ms"].items():
                samples[key].append(value)
            for key, value in (row["chrome"] or {}).items():
                if key not in ("waits", "frames", "dropped", "resets"):
                    samples["chrome_" + key].append(value)
    if not rows:
        raise ValueError("No receipts found.")
    for stats in stages.values():
        stats["initial_calls"] = stats["calls"] - stats["corrections"]
        if total := stats["cache_reported_prompt"]:
            stats["cache_pct"] = round(100 * stats["cached"] / total, 2)
    observed_waits = [r["chrome"]["waits"] for r in rows if "waits" in (r["chrome"] or {})]
    return {
        "runs": len(rows),
        "rendered": sum(row["rendered"] for row in rows),
        "stage_totals": dict(stages),
        "first_corrections": first,
        "chrome_waits": sum(observed_waits) if observed_waits else None,
        "last_branch": Counter(row["last_branch"] for row in rows if row["last_branch"]),
        "median_ms": {k: median(v) for k, v in samples.items()},
        "samples": {k: len(v) for k, v in samples.items()},
        "lessons": rows,
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--before", type=Path, nargs="+", required=True)
    parser.add_argument("--after", type=Path, nargs="+")
    parser.add_argument("--chrome", type=Path, nargs="+", default=[])
    parser.add_argument("--summary-only", action="store_true")
    args = parser.parse_args()
    try:
        chrome = browser(args.chrome)
        reports = {"before": cohort(args.before, chrome)}
        if args.after:
            reports["after"] = cohort(args.after, chrome)
        if args.summary_only:
            for summary in reports.values():
                del summary["lessons"]
        print(json.dumps(reports, indent=2, sort_keys=True))
    except (OSError, ValueError, TypeError, AttributeError):
        parser.error("Check the local lesson receipts and Chrome reports.")


if __name__ == "__main__":
    main()
