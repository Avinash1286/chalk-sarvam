import json
import wave
from fractions import Fraction

import av
import numpy as np
import pytest

from chalk.encode import encode_video, verify_video
from chalk.run import RunError


def _narration(path, count, rate=24_000):
    # Nonperiodic signal so a shifted or dropped sample breaks correlation.
    pcm = np.random.default_rng(42).integers(-8000, 8000, count, dtype=np.int16)
    with wave.open(str(path), "wb") as sound:
        sound.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        sound.writeframes(pcm.tobytes())
    return pcm


def _frames(count):
    canvas = np.full((1080, 1920, 3), 255, dtype=np.uint8)
    yield canvas
    # Mutating the source should not affect the previous picture on hold frames.
    canvas.fill(0)
    for index in range(1, count):
        yield canvas if index == 5 else None


def test_decoded_video_and_audio_clocks(tmp_path):
    path, wav = tmp_path / "output.mp4", tmp_path / "voice.wav"
    count = 72_001
    pcm = _narration(wav, count)
    encode_video(path, _frames(76), wav, frame_count=76, threads=2)
    data = path.read_bytes()
    assert 0 < data.index(b"moov") < data.index(b"mdat")
    result = verify_video(path, frame_count=76, duration_samples=count, sample_rate=24_000)
    assert json.loads(json.dumps(result)) == result
    assert (result["width"], result["height"], result["fps"], result["frames"]) == (
        1920,
        1080,
        25,
        76,
    )
    assert result["video_hold_samples"] == 959

    samples, keys, times = [], [], []
    with av.open(str(path)) as container:
        for frame in container.decode():
            if isinstance(frame, av.AudioFrame):
                samples.append(frame.to_ndarray()[0])
            else:
                i = len(times)
                if frame.key_frame:
                    keys.append(i)
                times.append(frame.pts * frame.time_base)
                if i in (0, 4, 5, 75):
                    value = frame.to_ndarray(format="rgb24")[540, 960]
                    assert np.all(value >= 250) if i < 5 else np.all(value <= 5)
    assert keys == [0, 75]
    assert times == [Fraction(i, 25) for i in range(76)]
    decoded = np.concatenate(samples)[:count]
    for segment in (slice(0, 4096), slice(-4096, None)):
        assert np.corrcoef(pcm[segment], decoded[segment])[0, 1] > 0.7


@pytest.mark.parametrize("count", [960, 1024, 24_001])
def test_exact_duration_even_at_audio_and_video_boundaries(tmp_path, count):
    path, wav = tmp_path / "clip.mp4", tmp_path / "voice.wav"
    _narration(wav, count)
    frames = (count + 959) // 960
    encode_video(path, _frames(frames), wav, frame_count=frames, threads=1)
    result = verify_video(path, frame_count=frames, duration_samples=count, sample_rate=24_000)
    assert result["duration_samples"] == count
    assert 0 <= result["video_hold_samples"] < 960
    with pytest.raises(RunError):
        verify_video(path, frame_count=frames, duration_samples=count - 1, sample_rate=24_000)
    path.write_bytes(path.read_bytes()[:100])
    with pytest.raises(RunError):
        verify_video(path, frame_count=frames, duration_samples=count, sample_rate=24_000)


@pytest.mark.parametrize("supplied", [0, 1, 3])
def test_generator_length_mismatch_preserves_existing_output(tmp_path, supplied):
    path, wav = tmp_path / "video.mp4", tmp_path / "voice.wav"
    path.write_bytes(b"previous")
    _narration(wav, 1920)
    with pytest.raises(RunError, match="frame count"):
        encode_video(path, _frames(supplied) if supplied else [], wav, frame_count=2, threads=1)
    assert path.read_bytes() == b"previous"


@pytest.mark.parametrize("image", [None, np.zeros((8, 8, 3), np.uint8)])
def test_invalid_first_frame_is_never_published(tmp_path, image):
    path, wav = tmp_path / "clip.mp4", tmp_path / "voice.wav"
    _narration(wav, 960)
    with pytest.raises(RunError):
        encode_video(path, [image], wav, frame_count=1, threads=1)
    assert not path.exists()


@pytest.mark.parametrize(("samples", "rate"), [(0, 24_000), (960, 16_000), (961, 24_000)])
def test_audio_must_fit_frame_schedule(tmp_path, samples, rate):
    wav = tmp_path / "voice.wav"
    _narration(wav, samples, rate)
    with pytest.raises(RunError, match="narration"):
        encode_video(tmp_path / "bad.mp4", _frames(1), wav, frame_count=1, threads=1)


@pytest.mark.parametrize("persistent", [False, True])
def test_conversion_memory_pressure_never_replays_encoded_packets(
    tmp_path, monkeypatch, persistent
):
    path, wav = tmp_path / "lesson.mp4", tmp_path / "voice.wav"
    _narration(wav, 9600)
    encode_video(path, _frames(10), wav, frame_count=10, threads=1)
    expected = path.read_bytes()
    converter = av.video.reformatter.VideoReformatter()
    calls = []
    delays = []

    class Fault:
        def reformat(self, frame, **kwargs):
            calls.append(frame)
            if len(calls) == 2 or (persistent and len(calls) > 2):
                raise av.error.MemoryError(12, "temporary allocation failure")
            return converter.reformat(frame, **kwargs)

    monkeypatch.setattr(av.video.reformatter, "VideoReformatter", Fault)
    monkeypatch.setattr("chalk.encode.time.sleep", delays.append)
    if persistent:
        with pytest.raises(RunError, match="Insufficient memory"):
            encode_video(path, _frames(10), wav, frame_count=10, threads=1)
        assert len(calls) == 5 and sum(delays) < 1
    else:
        path.unlink()
        encode_video(path, _frames(10), wav, frame_count=10, threads=1)
        assert len(calls) == 3 and len(delays) == 1
        verify_video(path, frame_count=10, duration_samples=9600, sample_rate=24_000)
    assert path.read_bytes() == expected
