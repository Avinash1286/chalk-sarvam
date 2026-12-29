"""Package saved scenes for offline HLS playback checks. No provider requests.

Run from the project root with python -m scripts.region_media --selection optimized.
The archive must include each complete board, director, saved selection, board
definition, measured timing and render.json. Use the archived soundtrack when
available. Otherwise mark the transport replay as silent.
"""

import argparse
import io
import json
import os
import shutil
import time
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2

from chalk.animation.production import prepare
from chalk.animation.stream_checks import verify_encoded_scene_fast
from chalk.animation.stream_media import IncrementalSceneStream
from chalk.animation.video_encoding import encode_stream_frames
from chalk.cues import frame
from chalk.encode import FPS, GOP, HEIGHT, SAMPLE_RATE, WIDTH
from chalk.languages import DEFAULT_VOICE
from chalk.paid import digest
from chalk.speech import write_wav
from chalk.storyboard.core import utterances


def load(path):
    return json.loads(path.read_bytes())


def frames(path, work, track, report, original, selection):
    sid = path.name
    directory = work / "inputs" / sid
    (directory / "image").mkdir(parents=True)
    hashes = {}
    for filename in ("image/board.png", "board.json"):
        shutil.copyfile(path / filename, directory / filename)
        hashes[filename] = digest((directory / filename).read_bytes())
    shutil.copyfile(path / f"{selection}.json", directory / "selectors.json")
    hashes["selectors.json"] = digest((directory / "selectors.json").read_bytes())
    scene = load(directory / "board.json")["scene"]
    if (path / "spoken.json").is_file():
        shutil.copyfile(path / "spoken.json", directory / "spoken.json")
    else:
        # Archived runs retain the authored script and measured word times.
        # Recover the single spoken unit from the full scene.
        units = utterances(scene, max_words=len(scene["narration"].split()))
        spoken = dict(id=sid, lead_in=0.2, tail_hold=0.8, narration=units)
        (directory / "spoken.json").write_text(json.dumps(spoken), encoding="utf-8")
    renderer, summary, *_ = prepare(
        directory,
        dict(id=sid, start_sample=0, sha256=hashes),
        load(path / "director.json"),
        track,
        work / sid,
        work / "cache",
        None,
        DEFAULT_VOICE,
    )
    if not summary["checks"]["final_frame_equals_resized_source"]:
        raise ValueError("Source pixel identity failed.")
    checks = summary["checks"]
    saved = original["checks"]
    if checks["source_frame_sha256"] != saved["source_frame_sha256"]:
        raise ValueError("Source pixels differ from archived render.")
    if not summary["timeline_review"]["pass"]:
        raise ValueError("Reveal timing audit failed.")
    # Compare decoded mask pixels. PNG compression can differ across platforms.
    before = {r["id"]: r["mask_sha256"] for r in saved["regions"]}
    after = {r["id"]: r["mask_sha256"] for r in checks["regions"]}
    changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    report.update(
        source="production-renderer",
        source_sha256=summary["source_sha256"],
        pixel_identity=True,
        matches_saved_png=original["source_sha256"] == summary["source_sha256"],
        matches_saved_masks=not changed,
        changed_regions=changed,
        region_count=len(after),
        matches_saved_timing=checks["pixel_timing_sha256"] == saved["pixel_timing_sha256"],
        timeline_verified=True,
        matches_saved_events=original["events"] == summary["events"],
        mode=summary["mode"],
    )
    return renderer.frames()


def _soundtrack(source, data):
    track = source / "assets/lesson.wav"
    if not track.exists():
        return None
    raw = track.read_bytes()
    if digest(raw) != data["audio_sha256"]:
        raise ValueError("Narration differs from the original lesson")
    with wave.open(io.BytesIO(raw)) as wav:
        if wav.getparams()[:4] != (1, 2, SAMPLE_RATE, data["duration_samples"]):
            raise ValueError("Unexpected narration format")
        return wav.readframes(wav.getnframes())


def package(root, lesson, threads, selection):
    source = root / "data" / lesson
    target = root / "media" / lesson
    target.mkdir(exist_ok=True, parents=True)
    data = load(source / "render.json")
    pcm = _soundtrack(source, data)
    ids = [scene["id"] for scene in data["scenes"]]
    reports = []
    start = 0
    with TemporaryDirectory(dir=root) as temp:
        work = Path(temp)
        stream = IncrementalSceneStream(work, ids, FPS)
        for index, original in enumerate(data["scenes"]):
            sid = original["id"]
            path = source / "assets" / sid
            track = load(path / "timing.json")
            samples = track["duration_samples"]
            count = frame(samples)
            if count != original["frame_count"] or frame(start) != original["start_frame"]:
                raise ValueError("Scene clock differs from archived frames.")
            report = dict(scene=sid, frames=count, start_frame=frame(start))
            wav = work / f"{sid}.wav"
            audio = (
                pcm[start * 2 : (start + samples) * 2] if pcm is not None else bytes(samples * 2)
            )
            if len(audio) != samples * 2:
                raise ValueError("Audio shorter than scene clock")
            wav.write_bytes(write_wav(audio))
            stream.register_scene_audio(
                index, wav, dict(id=sid, frame_count=count, start_sample=start)
            )
            clip = work / f"{sid}.mp4"
            begin = time.perf_counter()
            sequence = frames(path, work, track, report, original, selection)
            report["prepare_seconds"] = round(time.perf_counter() - begin, 3)
            encode_stream_frames(clip, sequence, FPS, GOP, threads, 6_000_000, "superfast")
            verify_encoded_scene_fast(
                clip, dict(size=[WIDTH, HEIGHT], fps=FPS, frame_count=count, scenes=[dict(id=sid)])
            )
            stream.approve(index, clip)
            report["total_seconds"] = round(time.perf_counter() - begin, 3)
            report["segments"] = len(stream.records[str(index)]["segments"])
            print(lesson, report, flush=True)
            reports.append(report)
            start += samples
        for segment in stream.public.glob("*.ts"):
            os.replace(segment, target / segment.name)
        result = dict(
            selection=selection,
            audio="verified narration" if pcm is not None else "silent AAC",
            duration=start / SAMPLE_RATE,
            scenes=reports,
        )
        (target / "replay.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        os.replace(stream.public / "index.m3u8", target / "index.m3u8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(".local/regions"))
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--selection", choices=("selectors", "optimized"), default="selectors")
    parser.add_argument("lessons", type=int, nargs="*", default=[1, 2, 4, 5, 6, 7])
    args = parser.parse_args()
    cv2.setNumThreads(1)
    for lesson in args.lessons:
        package(args.root, str(lesson), args.threads, args.selection)


if __name__ == "__main__":
    main()
