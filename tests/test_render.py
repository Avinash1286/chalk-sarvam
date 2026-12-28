"""Exercise the real board-to-MP4 path without a provider or OCR model download."""

import json

import av
import httpx
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from chalk import assets, regions, speech
from chalk.alignment import SAMPLE_RATE, align
from chalk.paid import digest
from chalk.render import render
from chalk.run import RunError, _encode


@pytest.fixture
def lesson(tmp_path, monkeypatch):
    def lettering(rgb, heading, labels, guided=False):
        # The fixture has known glyph rows. Measure and center the pixels normally.
        ink = rgb.min(axis=2) < 255
        row = np.arange(rgb.shape[0])[:, None]
        return [(heading, ink & (row < 180)), (labels[0], ink & (row > 650))]

    monkeypatch.setattr(regions, "locate_text", lettering)
    run = tmp_path / "colors"
    folder = run / "assets"
    jobs = []
    # Individually rounding these lengths up gives 26 frames. Together they need 25.
    for i, (name, samples, x, color) in enumerate(
        [("Red", 12_001, 384, "red"), ("Blue", 11_999, 1152, "blue")], 1
    ):
        sid = f"s{i:02}"
        base = folder / sid
        (base / "image").mkdir(parents=True)
        jobs.append({"scene_plan": {"id": sid}})
        image = Image.new("RGB", (1536, 864), "white")
        pen = ImageDraw.Draw(image)
        font = ImageFont.load_default(size=56)
        title = f"Color {i}"
        pen.text((90, 48), title, font=font, fill="black")
        pen.ellipse((x - 72, 360, x + 72, 504), fill=color, outline="black", width=4)
        pen.text((x - 48, 690), name, font=font, fill="black")
        image.save(base / "image" / "board.png")

        script = f"See {name}."
        beat = {
            "id": f"{sid}-b01",
            "phrase": script,
            "drawing": f"{name} circle",
            "position": "left" if i == 1 else "right",
            "labels": [{"text": name, "position": "below"}],
        }
        observations = [
            {"text": "See", "start": 0, "end": 0.2},
            {"text": name, "start": 0.24, "end": 0.44},
        ]
        track = align(script, observations, samples, [script])
        heading = {"text": title, "start_sample": 0}
        track.update(duration_samples=samples, heading=heading)
        label = {"text": name, "start_sample": 5760, "source": "saaras"}
        track["cues"][0].update(beat_id=beat["id"], labels=[label])
        director = {"id": sid, "heading": heading, "script": script, "beats": [beat]}
        (base / "director.json").write_bytes(_encode(director))
        (base / "timing.json").write_bytes(_encode(track))
        (base / "prompt.json").write_bytes(_encode({"features": [beat["drawing"]]}))
        (base / "observations.json").write_bytes(_encode(observations))
        pcm = np.random.default_rng(i).integers(-800, 800, samples, dtype=np.int16)
        (base / "narration.wav").write_bytes(speech.write_wav(pcm.tobytes()))
        assets._commit_scene(base, track)
    assets._assemble(folder, jobs, {})
    return run


def test_offline_paired_comparison_keeps_source_immutable_and_counts_each_board_once(lesson):
    from scripts.benchmark_reveals import compare

    def files():
        return {p: digest(p.read_bytes()) for p in lesson.rglob("*") if p.is_file()}

    before = files()
    result = compare([lesson, lesson])
    assert result["distinctBoards"] == 2
    for variant in ("classic", "layered"):
        assert result[variant]["frames"] == 25
        assert result[variant]["missingPlannedLabels"] == 0
        assert result[variant]["activeFramePercent"] > 0
    assert files() == before


def test_render_across_fractional_cuts_and_replay_review(lesson):
    options = {"root": lesson.parent, "run_id": lesson.name, "threads": 1}
    result = render(**options)
    movie = lesson / "lesson.mp4"
    assert result == json.loads((lesson / "render.json").read_bytes())
    assert result["video_sha256"] == digest(movie.read_bytes())
    assert result["frames"] == 25 and result["duration_samples"] == SAMPLE_RATE
    scenes = result["scenes"]
    assert [(s["start_frame"], s["frame_count"]) for s in scenes] == [(0, 13), (13, 12)]
    for scene in scenes:
        assert scene["checks"]["final_frame_equals_resized_source"]
        assert scene["heading_shift_px"] > 0
        assert abs(scene["heading_offset_output_px"]) <= 1
        assert not scene["unlocated_words"]

    # Verify the visible MP4, independently of the schedule and pre-encode audit.
    with av.open(str(movie)) as container:
        for i, frame in enumerate(container.decode(video=0)):
            rgb = frame.to_ndarray(format="rgb24")
            assert (rgb[850:970] < 100).any() == (6 <= i < 13 or i >= 19)
            if i == 12:
                assert rgb[540, 480, 0] > 210 and rgb[540, 480, 2] < 40
            elif i == 13:
                assert rgb[540, 480].min() > 240
            elif i == 24:
                assert rgb[540, 1440, 2] > 210 and rgb[540, 1440, 0] < 40

    review = lesson / "assignment.json"
    mapping = json.loads(review.read_bytes())
    cached = list((lesson / "render-cache" / "maps").glob("*.npz"))
    assert len(cached) == 2
    stamps = [path.stat().st_mtime_ns for path in cached]
    replay = render(**options, review_path=review)
    assert [path.stat().st_mtime_ns for path in cached] == stamps
    assert all(scene["mode"] == "reviewed" for scene in replay["scenes"])
    assert [s["checks"] for s in replay["scenes"]] == [s["checks"] for s in scenes]

    mapping["s01"]["signature"] = "stale"
    invalid = lesson / "stale.json"
    invalid.write_bytes(_encode(mapping))
    with pytest.raises(RunError, match="does not match"):
        render(**options, review_path=invalid)
    assert digest(movie.read_bytes()) == replay["video_sha256"]
    assert json.loads((lesson / "render.json").read_bytes()) == replay


def test_vision_renders_and_reuses_receipts_separately_from_trace_cache(lesson):
    calls = []

    def reply(request):
        content = json.loads(request.content)["messages"][1]["content"][0]["text"]
        detail = json.loads(content)
        beat = detail["beats"][0]["id"]
        calls.append(beat)
        mapping = {r["id"]: beat for r in detail["candidates"]}
        choice = {"finish_reason": "stop", "message": {"content": json.dumps(mapping)}}
        return httpx.Response(200, json={"model": "inkling-2-small", "choices": [choice]})

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        options = dict(root=lesson.parent, run_id=lesson.name, threads=1, client=client)
        first = render(**options, key="fixture-vision-key")
        second = render(**options)
    assert calls == ["s01-b01", "s02-b01"]
    assert len(list((lesson / "vision").glob("*/receipt.json"))) == 2
    assert all(s["mode"] == "cerebras" for s in first["scenes"])
    assert first["video_sha256"] == second["video_sha256"]


def test_null_review_cannot_silently_select_local_assignment(lesson):
    review = lesson / "review.json"
    review.write_bytes(_encode({"s01": None, "s02": None}))
    with pytest.raises(RunError, match="review entry"):
        render(root=lesson.parent, run_id=lesson.name, review_path=review)
    assert not (lesson / "assignment.json").exists()


@pytest.mark.parametrize("error", ["board", "timeline", "cue"])
def test_reject_damaged_lesson_before_publishing(lesson, error):
    folder = lesson / "assets"
    manifest_path = folder / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    if error == "board":
        (folder / "s02" / "image" / "board.png").write_bytes(b"damaged")
        match = "changed asset"
    elif error == "timeline":
        manifest["scenes"][1]["start_sample"] += 1
        match = "timeline"
    else:
        timing = folder / "s01" / "timing.json"
        track = json.loads(timing.read_bytes())
        cue = track["cues"][0]
        cue["labels"][0]["start_sample"] = cue["end_sample"]
        timing.write_bytes(_encode(track))
        manifest["scenes"][0]["sha256"]["timing.json"] = digest(timing.read_bytes())
        match = "cue order"
    manifest_path.write_bytes(_encode(manifest))
    with pytest.raises(RunError, match=match):
        render(root=lesson.parent, run_id=lesson.name)
    assert not (lesson / "lesson.mp4").exists()
    assert not (lesson / "render.json").exists()


def test_reviewed_v2_assignment_keeps_the_saved_reveal_timing(lesson, monkeypatch, tmp_path):
    from chalk import render as engine

    folder = lesson / "assets"
    scene = engine._inputs(folder)["scenes"][0]
    load = engine._scene_data

    def early_phrase(directory, item):
        director, track = load(directory, item)
        director["reveal_version"] = 2
        track["cues"][0]["end_sample"] = 6000
        return director, track

    monkeypatch.setattr(engine, "_scene_data", early_phrase)

    def prepare(name, review):
        work = tmp_path / name
        work.mkdir()
        _, summary, selection, *_ = engine._render_scene(
            folder, scene, work, work / "cache", review, "", None
        )
        return summary, selection

    original, selection = prepare("first", None)
    replay, _ = prepare("review", selection)
    # The drawing continues through silence after the sixth frame.
    reveal = next(e for e in original["events"] if e["action"] == "reveal")
    assert reveal["end_frame"] > 7
    assert original["events"] == replay["events"]
    assert original["checks"]["pixel_timing_sha256"] == replay["checks"]["pixel_timing_sha256"]
