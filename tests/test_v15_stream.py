"""Offline real-codec checks for the production whiteboard stream."""

from hashlib import sha256
from itertools import repeat
from pathlib import Path
from threading import Event

import av
import numpy as np
import pytest

from chalk.animation.stream_checks import verify_encoded_scene_fast, verify_export_stream_copy
from chalk.animation.stream_media import IncrementalSceneStream, _continue_transport, prepare_aac
from chalk.animation.video_encoding import encode_stream_frames
from chalk.incremental import _next_clip, _opening_ready, completed_slots, publish
from chalk.speech import write_wav
from chalk.storyboard.core import SAMPLE_RATE, PlanError


def _clip(work: Path, sid: str, count: int, color: int, frequency: int):
    def frames():
        rgb = np.full((1080, 1920, 3), 255, np.uint8)
        rgb[:, :960] = color
        yield rgb
        yield from repeat(None, count - 1)

    clip = work / f"{sid}.mp4"
    encode_stream_frames(clip, frames(), 25, 75, 2, 6_000_000, "superfast")
    timeline = {"frame_count": count, "size": [1920, 1080], "fps": 25, "scenes": [{"id": sid}]}
    (review,) = verify_encoded_scene_fast(clip, timeline)
    assert review["pass"] and review["scene"] == sid
    pcm = np.zeros(count * 960, dtype="<i2")
    signal = pcm[4_800:-19_200]
    signal[:] = 8192 * np.sin(2 * np.pi * frequency * np.arange(signal.size) / SAMPLE_RATE)
    wav = work / f"{sid}.wav"
    wav.write_bytes(write_wav(pcm.tobytes()))
    return (
        clip,
        wav,
        {"id": sid, "frame_count": count, "wav_sha256": sha256(wav.read_bytes()).hexdigest()},
    )


def test_stream_copy_reverse_approval_and_no_cross_scene_drift(tmp_path):
    stream = IncrementalSceneStream(tmp_path, ["s01", "s02"], 25)
    second, wav2, stamp2 = _clip(tmp_path, "s02", 48, 160, 1200)
    stamp2["start_sample"] = 80 * 960
    prepared = tmp_path / "prepared.m4a"
    with prepare_aac(wav2, prepared):
        pass
    stamp2["aac_sha256"] = sha256(prepared.read_bytes()).hexdigest()
    with pytest.raises(PlanError, match="Prepared AAC differs"):
        stream.register_scene_audio(1, wav2, {**stamp2, "aac_sha256": "0" * 64}, prepared=prepared)
    stream.register_scene_audio(1, wav2, stamp2, prepared=prepared)
    stream.approve(1, second)
    segments = []

    def emit(index, data, seconds):
        assert data[:1] == b"G" and len(data) % 188 == 0
        segments.append((index, seconds))

    assert stream.publish_ready(emit) == 0
    assert not segments
    first, wav1, stamp1 = _clip(tmp_path, "s01", 80, 16, 600)
    stamp1["start_sample"] = 0
    with pytest.raises(PlanError, match="WAV differs"):
        stream.register_scene_audio(0, wav1, {**stamp1, "wav_sha256": stamp2["wav_sha256"]})
    stream.register_scene_audio(0, wav1, stamp1)
    stream.approve(0, first)

    def fail_second(index, data, seconds):
        if index == 1:
            raise TimeoutError
        emit(index, data, seconds)

    with pytest.raises(TimeoutError):
        stream.publish_ready(fail_second)
    assert stream.publish_ready(emit) == 2
    assert stream.publish_ready(emit) == 0
    assert segments == [(0, 3), (1, 5 / 25), (2, 48 / 25)]
    output = tmp_path / "lesson.mp4"
    receipt = stream.finish(output)
    assert receipt["video_packet_count"] == 128
    assert receipt["audio_packet_count"] == 121
    timeline = {"frame_count": 128, "duration": 128 / 25, "fps": 25}
    review = verify_export_stream_copy(output, timeline, receipt, tmp_path)
    assert review["pass"] and review["packet_hash_verified"]
    with av.open(str(output)) as finished:
        video = finished.streams.video[0]
        assert video.average_rate == 25
        packets = [pkt for pkt in finished.demux(video) if pkt.dts is not None]
        assert [i for i, pkt in enumerate(packets) if pkt.is_keyframe] == [0, 75, 80]
        assert [pkt.pts * pkt.time_base * 25 for pkt in packets] == list(range(128))
    with av.open(str(output)) as finished:
        audio = finished.streams.audio[0]
        assert audio.start_time == 0
        assert audio.codec_context.rate == SAMPLE_RATE and audio.codec_context.channels == 1
        samples = np.concatenate([f.to_ndarray()[0] for f in finished.decode(audio=0)])
        assert len(samples) == 128 * 960
        for start, frequency in ((0, 600), (80 * 960, 1200)):
            window = samples[start + 6_000 : start + 18_000]
            peak = np.argmax(np.abs(np.fft.rfft(window)))
            assert peak * SAMPLE_RATE / len(window) == frequency
    restored = IncrementalSceneStream(tmp_path, ["s01", "s02"], 25)
    restored.approve(1, second)
    with pytest.raises(PlanError, match="approved HLS scene changed"):
        restored.approve(1, first)
    path = tmp_path / "stream" / receipt["scenes"][0]["segments"][0]["file"]
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(PlanError, match="missing or changed"):
        restored.publish_ready(emit)
    with pytest.raises(PlanError, match="missing or changed"):
        restored.finish(output)


def test_hls_continuity_matches_animator_across_segment_boundaries():
    # Compare raw packets to the scalar algorithm, including wrap, adaptation
    # fields, null packets, and PIDs whose first packet arrives mid-segment.
    rng = np.random.default_rng(7)
    counters = {"0": 15, "256": 3}
    expected = counters.copy()
    for size in (1, 86, 63, 5701):
        packets = rng.integers(0, 256, size=(size, 188), dtype=np.uint8)
        pids = rng.choice([0, 17, 256, 257, 4096, 8189, 8191], size)
        packets[:, 0] = 0x47
        packets[:, 1] = (packets[:, 1] & 0xE0) | (pids >> 8)
        packets[:, 2] = pids & 255
        actual = _continue_transport(packets.tobytes(), counters)
        for packet, pid in zip(packets, pids, strict=True):
            if pid == 0x1FFF:
                continue
            header = int(packet[3])
            previous = expected.get(str(pid))
            count = 0 if previous is None else (previous + int(bool(header & 16))) % 16
            expected[str(pid)] = count
            packet[3] = (header & 0xF0) | count
        assert actual == packets.tobytes()
        assert counters == expected

    with pytest.raises(PlanError, match="Incomplete"):
        _continue_transport(bytes(187), counters)
    with pytest.raises(PlanError, match="sync"):
        _continue_transport(bytes(188), counters)


def test_missing_ffmpeg_is_reported_before_codec_start(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    with (
        pytest.raises(PlanError, match="ffmpeg on the worker PATH"),
        prepare_aac(tmp_path / "source.wav", tmp_path / "output.m4a"),
    ):
        pytest.fail("Unexpected encoder start")


def test_decodable_opening_is_delivered_before_encoding_finishes(tmp_path):
    # Prevent the renderer from finishing scene 1 until its opening has
    # actually arrived. No timing-dependent assertions on a shared CPU.
    first_ready = Event()
    scenes = []
    assets = tmp_path / "assets"
    for sid, count in [("s01", 160), ("s02", 48)]:
        (assets / sid).mkdir(parents=True)
        wav = write_wav(bytes(count * 960 * 2))
        (assets / sid / "narration.wav").write_bytes(wav)
        scenes.append(
            {
                "id": sid,
                "duration_samples": count * 960,
                "sha256": {"board.json": "0" * 64, "narration.wav": sha256(wav).hexdigest()},
            }
        )

    def prepare(scene, audio):
        def frames():
            rgb = np.full((1080, 1920, 3), 255, np.uint8)
            for i in range(count):
                if i == 120:
                    assert first_ready.wait(timeout=15)
                if i % 15 == 0:
                    rgb[:, i : i + 15] = (64, 128, 96)
                    yield rgb
                else:
                    yield None

        count = scene["duration_samples"] // 960
        summary = dict(frame_count=count, events=[], parts=[], members={})
        return frames(), summary, {}, {"cues": []}, (1920, 1080)

    times = []
    maps = []
    playable = []
    work = tmp_path / "streamed"

    def on_scene(frame, cues, *, segment):
        maps.append((frame, cues["scene"], cues["endMs"], segment))

    def on_segment(index, data, duration):
        if index == 0:
            assert not playable
            assert maps == [(0, 1, 6400, 0)]
            stream = IncrementalSceneStream(work, ["s01", "s02"], 25)
            assert not stream.records
            with pytest.raises(PlanError, match="every approved scene"):
                stream.finish(work / "premature.mp4")
            assert "#EXT-X-ENDLIST" not in (work / "stream/index.m3u8").read_text()
            assert data == next((work / "stream").glob("*.ts")).read_bytes()
            first_ready.set()
        times.append((index, duration))

    def run(path, callback):
        return publish(
            path,
            assets,
            {"language": "hi-IN"},
            completed_slots({"scenes": scenes}),
            2,
            prepare,
            on_scene if callback else None,
            callback,
            (lambda: playable.append(len(times))) if callback else None,
            8.32,
        )

    streamed = run(work, on_segment)
    assert times == [(0, 3), (1, 3), (2, 0.4), (3, 1.92)]
    assert maps == [(0, 1, 6400, 0), (160, 2, 8320, 3)]
    assert len(playable) == 1 and playable[0] >= 3
    reference = run(tmp_path / "full", None)
    assert streamed[4]["packet_hash_verified"]
    assert streamed[4]["video_sha256"] == reference[4]["video_sha256"]
    for segment in (work / "stream").glob("*.ts"):
        assert segment.read_bytes() == (tmp_path / "full/stream" / segment.name).read_bytes()


def test_opening_checkpoint_rejects_a_replaced_scene(tmp_path):
    work = tmp_path / "streamed"
    stream = IncrementalSceneStream(work, ["s01"], 25)
    other, wav, stamp = _clip(work, "s01", 304, 32, 440)
    stamp["start_sample"] = 0
    stream.register_scene_audio(0, wav, stamp)
    rgb = np.full((1080, 1920, 3), 224, np.uint8)
    original = work / "original.mp4"
    emitted = []

    def opening(head):
        stream.approve(0, head, opening=True)
        assert stream.publish_ready(lambda i, data, duration: emitted.append((i, duration))) == 1
        assert not stream.records
        assert "#EXT-X-ENDLIST" not in (work / "stream/index.m3u8").read_text()

    encode_stream_frames(
        original,
        [rgb, *repeat(None, 303)],
        25,
        75,
        2,
        6_000_000,
        "superfast",
        on_opening=opening,
        opening_gops=3,
    )
    assert emitted == [(0, 3), (1, 3), (2, 3)]
    restored = IncrementalSceneStream(work, ["s01"], 25)
    restored.register_scene_audio(0, wav, stamp)
    with pytest.raises(PlanError, match="approved opening changed"):
        restored.approve(0, other)
    assert not restored.records
    restored.approve(0, original)
    assert restored.finish(work / "final.mp4")["video_packet_count"] == 304


def test_opening_reserves_two_slots_until_both_have_started():
    assert _next_clip({"s03": 3}, set()) is None
    assert _next_clip({"s03": 3}, {"s01"}) is None
    assert _next_clip({"s03": 3}, {"s02"}) is None
    assert _next_clip({"s03": 3, "s02": 2}, {"s01"}) == "s02"
    assert _next_clip({"s03": 3, "s01": 1}, {"s02"}) == "s01"
    assert _next_clip({"s04": 4, "s03": 3}, {"s01", "s02"}) == "s03"


def test_idle_slot_can_preencode_third_clip_but_never_delay_second():
    waiting = {"s03": 3, "s04": 4}
    assert _next_clip(waiting, {"s01"}, opening_complete=True) == "s03"
    assert _next_clip(waiting, {"s01"}, opening_complete=True, active=1) is None
    waiting.pop("s03")
    assert _next_clip(waiting, {"s01", "s03"}, opening_complete=True) is None
    waiting["s02"] = 2
    assert _next_clip(waiting, {"s01", "s03"}, opening_complete=True, active=1) == "s02"


def test_opening_needs_both_a_sustainable_encode_and_a_safe_later_forecast():
    first, second, third = [
        dict(id=sid, stage="encoding", since=10, audio_ready=8, duration=18)
        for sid in ("s01", "s02", "s03")
    ]
    progress = {"started": 1, "target_seconds": 60, "scenes": [first, second, third]}
    assert not _opening_ready(progress, [10.1], 10.1)
    assert _opening_ready(progress, [10.3, 10.6], 10.6)
    assert not _opening_ready(progress, [11, 12], 12)
    assert _opening_ready(progress, [11, 12, 13], 13)
    assert not _opening_ready(progress, [11, 12, 13], 15)
    assert not _opening_ready(progress, [11, 12, 14], 14)
    assert not _opening_ready(progress, [11, 12, float("nan")], 14)
    second["stage"] = "art_ready"
    assert not _opening_ready(progress, [11, 12, 13], 13)
    second["stage"] = "verifying"
    third["stage"] = "queued"
    assert not _opening_ready(progress, [11, 12, 13], 13)
    third["stage"] = "art_ready"
    assert _opening_ready(progress, [11, 12, 13], 13)
    third["provider_wait"] = True
    assert not _opening_ready(progress, [11, 12, 13], 13)
