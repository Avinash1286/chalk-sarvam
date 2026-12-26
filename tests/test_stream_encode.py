"""Check the real H.264 slices and AAC payloads in both delivery formats."""

import io
import re

import av
import numpy as np
import pytest

from chalk.encode import verify_video
from chalk.run import RunError
from chalk.speech import write_wav
from chalk.stream_encode import encode_stream


def _frames(count):
    canvas = np.full((1080, 1920, 3), 255, dtype=np.uint8)
    for i in range(count):
        if i % 12 == 0:
            canvas[100:500, 10 * i : 10 * i + 50] = (20, 60, 220)
            yield canvas
        else:
            yield None


def _speech(path, count):
    pcm = np.random.default_rng(42).integers(-4000, 4000, count, dtype=np.int16)
    path.write_bytes(write_wav(pcm.tobytes()))


def _packets(data, fmt):
    slices, audio = [], []
    with av.open(io.BytesIO(data), format=fmt) as movie:
        video = movie.streams.video[0]
        convert = av.bitstream.BitStreamFilterContext("h264_mp4toannexb", video)
        for packet in movie.demux():
            if not packet.size or packet.pts < 0:
                continue
            clock = packet.pts * packet.time_base
            if packet.stream.type == "video":
                # TS adds access unit delimiters and repeats SPS/PPS on cuts.
                for raw in convert.filter(packet):
                    for nal in re.split(rb"\x00\x00\x00?\x01", bytes(raw)):
                        if nal and nal[0] & 31 in (1, 5):
                            slices.append((clock, nal))
            else:
                # ADTS headers are not part of the encoded AAC payload.
                audio.append((clock, bytes(packet)[7:] if fmt == "mpegts" else bytes(packet)))
    return slices, audio


def test_segments_arrive_during_render_and_match_mp4(tmp_path):
    output = tmp_path / "movie.mp4"
    speech = tmp_path / "audio.wav"
    count = 158
    samples = 960 * count - 17
    _speech(speech, samples)
    parts = []
    progress = []

    def frames():
        for i, image in enumerate(_frames(count)):
            progress.append(i)
            yield image

    def publish(index, data, duration):
        assert index == len(parts)
        if index == 0:
            assert len(progress) < count
        assert not output.exists()
        assert len(data) % 188 == 0
        assert data[::188] == b"G" * (len(data) // 188)
        parts.append((data, duration))

    encode_stream(output, frames(), speech, frame_count=count, threads=2, on_segment=publish)
    assert [d for _, d in parts] == [3.0, 3.0, 0.32]
    verify_video(output, frame_count=count, duration_samples=samples, sample_rate=24_000)
    mp4 = output.read_bytes()
    assert 0 < mp4.index(b"moov") < mp4.index(b"mdat")
    video, audio = [], []
    for index, (data, _) in enumerate(parts):
        pictures, sounds = _packets(data, "mpegts")
        assert pictures[0][0] == 3 * index
        assert pictures[0][1][0] & 31 == 5  # Each segment starts with an IDR slice.
        video.extend(pictures)
        audio.extend(sounds)
    assert video and audio
    assert [t * 24_000 for t, _ in audio] == list(range(0, samples, 1024))
    assert (video, audio) == _packets(mp4, "mp4")


@pytest.mark.parametrize("count", [1, 75, 76])
def test_short_and_exact_gop_boundaries(tmp_path, count):
    speech, output = tmp_path / "source.wav", tmp_path / "movie.mp4"
    samples = (count - 1) * 960 + 1
    _speech(speech, samples)
    parts = []
    encode_stream(
        output,
        _frames(count),
        speech,
        frame_count=count,
        threads=1,
        on_segment=lambda *part: parts.append(part),
    )
    assert [d for _, _, d in parts] == ([3.0, 0.04] if count == 76 else [count / 25])
    decoded = 0
    for _, data, _ in parts:
        with av.open(io.BytesIO(data), format="mpegts") as segment:
            for frame in segment.decode(video=0):
                assert frame.pts * frame.time_base * 25 == decoded
                decoded += 1
    assert decoded == count
    verify_video(output, frame_count=count, duration_samples=samples, sample_rate=24_000)


def test_publication_failure_preserves_previous_download(tmp_path):
    speech, output = tmp_path / "source.wav", tmp_path / "movie.mp4"
    _speech(speech, 960 * 96)
    output.write_bytes(b"previous")

    def reject(*_):
        raise RunError("Segment store unavailable.")

    with pytest.raises(RunError, match="unavailable"):
        encode_stream(output, _frames(96), speech, frame_count=96, threads=1, on_segment=reject)
    assert output.read_bytes() == b"previous"
