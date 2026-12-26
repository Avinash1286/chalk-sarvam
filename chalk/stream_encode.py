"""Publish complete MPEG-TS segments while encoding the downloadable MP4."""

import wave
from collections.abc import Callable, Iterable
from pathlib import Path
from tempfile import TemporaryDirectory

import av
import numpy as np

from .encode import FPS, GOP, SAMPLE_RATE, _check_length, _mux
from .run import RunError

type SegmentHandler = Callable[[int, bytes, float], None]


class _StreamMux:
    """The MP4 owns the encoders. HLS receives only their compressed packets."""

    def __init__(self, mp4, hls, folder: Path, frame_count: int, publish: SegmentHandler):
        self.mp4 = mp4
        self.hls = hls
        self.folder = folder
        self.frame_count = frame_count
        self.publish = publish
        self.streams = []
        self.index = 0
        self.pictures = 0

    def add_stream(self, *args, **kwargs):
        return self.mp4.add_stream(*args, **kwargs)

    def mux(self, packets):
        for packet in packets:
            if not self.streams:
                # Copy finalized codec parameters, including H.264 SPS/PPS and
                # AAC AudioSpecificConfig, before either muxer rescales the PTS.
                self.mp4.start_encoding()
                self.streams = [
                    self.hls.add_stream_from_template(stream) for stream in self.mp4.streams
                ]
            video = packet.stream.type == "video"
            # MP4 edit lists remove AAC encoder priming. MPEG-TS has no edit
            # list, so omit only that negative-time packet on the TS branch.
            if video or packet.pts >= 0:
                copy = av.Packet(bytes(packet))
                copy.stream = self.streams[packet.stream.index]
                copy.time_base = packet.time_base
                copy.pts, copy.dts = packet.pts, packet.dts
                copy.duration = packet.duration
                copy.is_keyframe = packet.is_keyframe
                self.hls.mux(copy)
            self.mp4.mux(packet)
            self.pictures += int(video)
            if self.pictures > (self.index + 1) * GOP:
                self.publish_ready()

    def publish_ready(self) -> None:
        # FFmpeg renames each .tmp after flushing the last complete TS packet.
        while self.index * GOP < self.frame_count:
            path = self.folder / f"segment{self.index}.ts"
            if not path.is_file():
                return
            size = min(GOP, self.frame_count - self.index * GOP)
            self.publish(self.index, path.read_bytes(), size / FPS)
            path.unlink()
            self.index += 1


def encode_stream(
    output: Path,
    frames: Iterable[np.ndarray | None],
    narration: Path,
    *,
    frame_count: int,
    threads: int,
    on_segment: SegmentHandler,
) -> None:
    """Send independent, zero-indexed TS segments with continuous presentation time."""
    if type(threads) is not int or threads < 1:
        raise RunError("Choose a positive video encoder thread count.")
    if not {"libx264", "aac"}.issubset(av.codecs_available):
        raise RunError("PyAV needs both libx264 and AAC to encode this video.")
    mp4_options = {"movflags": "+faststart", "movie_timescale": str(SAMPLE_RATE)}
    hls_options = {
        "hls_time": str(GOP // FPS),
        "hls_list_size": "0",
        "hls_segment_type": "mpegts",
        "hls_flags": "temp_file+independent_segments",
    }
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(narration), "rb") as source:
            if source.getnchannels() != 1 or source.getsampwidth() != 2:
                raise RunError("The narration WAV must be mono PCM16.")
            _check_length(frame_count, source.getnframes(), source.getframerate())
            with TemporaryDirectory(dir=output.parent) as directory:
                folder = Path(directory)
                movie = folder / "video.mp4"
                playlist = folder / "segment.m3u8"
                with (
                    av.open(str(movie), "w", format="mp4", options=mp4_options) as mp4,
                    av.open(str(playlist), "w", format="hls", options=hls_options) as hls,
                ):
                    muxer = _StreamMux(mp4, hls, folder, frame_count, on_segment)
                    _mux(muxer, frames, source, frame_count, threads)
                # Closing HLS commits the last segment, even for a single frame.
                muxer.publish_ready()
                if muxer.index != (frame_count + GOP - 1) // GOP:
                    raise RunError("HLS did not produce every scheduled segment.")
                movie.replace(output)
    except (OSError, EOFError, wave.Error, av.FFmpegError):
        raise RunError("Could not read the narration or package the MP4 and HLS.") from None
