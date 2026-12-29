"""Single-pass MP4 encoding and independent playback checks on the narration clock."""

import gc
import time
import wave
from collections.abc import Iterable
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

import av
import numpy as np

from .alignment import SAMPLE_RATE
from .run import RunError

WIDTH, HEIGHT, FPS = 1920, 1080, 25
GOP = 3 * FPS
_FRAME_CLOCK = Fraction(1, FPS)
_AUDIO_CLOCK = Fraction(1, SAMPLE_RATE)
_SAMPLES_PER_FRAME = SAMPLE_RATE // FPS


def _check_length(count: int, samples: int, rate: int) -> None:
    if any(type(value) is not int for value in (count, samples, rate)):
        raise RunError("Frame count, narration length and sample rate must be integers.")
    if rate != SAMPLE_RATE or samples <= 0 or count != (samples * FPS + rate - 1) // rate:
        raise RunError("Frame count must cover the 24 kHz narration to the next whole frame.")


def _convert_frame(converter, rgb: np.ndarray) -> av.VideoFrame:
    # Only this stateless step is safe to repeat. Once submitted, an encoder
    # or muxer may already have consumed the frame, even when it raises.
    for delay in (0.1, 0.25, 0.5, None):
        try:
            frame = av.VideoFrame.from_numpy_buffer(rgb, format="rgb24")
            return converter.reformat(frame, format="yuv420p", interpolation="BICUBIC")
        except MemoryError:
            if delay is None:
                raise RunError("Insufficient memory to convert a video frame.") from None
            if delay == 0.1:
                gc.collect()
            time.sleep(delay)


def _mux(
    container: av.container.OutputContainer,
    frames: Iterable[np.ndarray | None],
    source: wave.Wave_read,
    frame_count: int,
    threads: int,
) -> None:
    video = container.add_stream("libx264", rate=FPS)
    codec = video.codec_context
    codec.width, codec.height = WIDTH, HEIGHT
    codec.pix_fmt = "yuv420p"
    codec.time_base = _FRAME_CLOCK
    codec.bit_rate = 6_000_000
    codec.gop_size = GOP
    codec.thread_count = threads
    codec.options = {"preset": "superfast", "bf": "0", "keyint_min": str(GOP), "sc_threshold": "0"}

    audio = container.add_stream("aac", rate=SAMPLE_RATE)
    audio.codec_context.layout = "mono"
    audio.codec_context.time_base = _AUDIO_CLOCK
    audio.codec_context.bit_rate = 192_000
    audio.codec_context.thread_count = 1

    converter = av.video.reformatter.VideoReformatter()
    picture = None
    written = 0
    for rgb in frames:
        if written >= frame_count:
            raise RunError("More pictures than the scheduled frame count.")
        if rgb is not None:
            if (
                not isinstance(rgb, np.ndarray)
                or rgb.shape != (HEIGHT, WIDTH, 3)
                or rgb.dtype != np.uint8
                or not rgb.flags.c_contiguous
            ):
                raise RunError("Expected a contiguous 1920 by 1080 RGB byte array.")
            # Conversion owns the YUV planes, so the renderer can reuse its RGB buffer.
            picture = None  # Drop our previous YUV reference before allocating the next.
            picture = _convert_frame(converter, rgb)
            picture.time_base = _FRAME_CLOCK
        if picture is None:
            raise RunError("The first frame must contain an image.")
        picture.pts = written
        container.mux(video.encode(picture))

        # Feed the AAC encoder exactly the source samples under this frame. Its
        # internal FIFO handles the mismatch between 960-sample and 1024-sample blocks.
        start = written * _SAMPLES_PER_FRAME
        count = min(_SAMPLES_PER_FRAME, source.getnframes() - start)
        data = source.readframes(count)
        if len(data) != count * 2:
            raise RunError("The narration WAV is truncated.")
        pcm = np.frombuffer(data, dtype=np.int16).reshape(1, count)
        sound = av.AudioFrame.from_ndarray(pcm, format="s16", layout="mono")
        sound.sample_rate = SAMPLE_RATE
        sound.time_base, sound.pts = _AUDIO_CLOCK, start
        container.mux(audio.encode(sound))
        written += 1

    if written != frame_count:
        raise RunError("Fewer pictures than the scheduled frame count.")
    container.mux(audio.encode())
    container.mux(video.encode())


def encode_video(
    output: Path,
    frames: Iterable[np.ndarray | None],
    narration: Path,
    *,
    frame_count: int,
    threads: int,
) -> None:
    """Publish only a finalized file. A None frame holds the previous image."""
    if type(threads) is not int or threads < 1:
        raise RunError("Choose a positive video encoder thread count.")
    if not {"libx264", "aac"}.issubset(av.codecs_available):
        raise RunError("PyAV needs both libx264 and AAC to encode this video.")
    # Use audio ticks for MP4 edit lists to preserve the exact AAC priming trim.
    options = {"movflags": "+faststart", "movie_timescale": str(SAMPLE_RATE)}
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(narration), "rb") as source:
            if source.getnchannels() != 1 or source.getsampwidth() != 2:
                raise RunError("The narration WAV must be mono PCM16.")
            _check_length(frame_count, source.getnframes(), source.getframerate())
            with TemporaryDirectory(dir=output.parent) as directory:
                temp = Path(directory) / "video.mp4"
                with av.open(str(temp), "w", format="mp4", options=options) as container:
                    _mux(container, frames, source, frame_count, threads)
                temp.replace(output)
    except (OSError, EOFError, wave.Error, av.FFmpegError):
        raise RunError("Could not read the narration or write the MP4.") from None


def verify_video(
    path: Path,
    *,
    frame_count: int,
    duration_samples: int,
    sample_rate: int,
    scene_starts: tuple[int, ...] = (0,),
) -> dict:
    """Decode both tracks and verify every presentation timestamp from zero."""
    _check_length(frame_count, duration_samples, sample_rate)
    frames = samples = 0
    keys = {
        i
        for start, stop in zip(scene_starts, (*scene_starts[1:], frame_count), strict=True)
        for i in range(start, stop, GOP)
    }
    try:
        with av.open(str(path), "r", format="mp4") as container:
            tracks = container.streams
            if len(tracks) != 2 or len(tracks.video) != 1 or len(tracks.audio) != 1:
                raise RunError("Expected one video and one narration track.")
            video, audio = tracks.video[0], tracks.audio[0]
            if (
                video.codec_context.name != "h264"
                or video.average_rate != FPS
                or video.start_time != 0
                or video.duration is None
                or video.duration * video.time_base != frame_count * _FRAME_CLOCK
            ):
                raise RunError("The MP4 video track does not match the frame schedule.")
            if (
                audio.codec_context.name != "aac"
                or audio.codec_context.channels != 1
                or audio.codec_context.sample_rate != SAMPLE_RATE
                or audio.start_time != 0
                or audio.time_base != _AUDIO_CLOCK
                or audio.duration != duration_samples
            ):
                raise RunError("The MP4 audio track does not match the narration.")
            for frame in container.decode():
                if frame.is_corrupt or frame.pts is None:
                    raise RunError("A decoded frame is corrupt or untimed.")
                timestamp = frame.pts * frame.time_base
                if isinstance(frame, av.VideoFrame):
                    if (
                        timestamp != frames * _FRAME_CLOCK
                        or (frame.width, frame.height) != (WIDTH, HEIGHT)
                        or frame.format.name != "yuv420p"
                        or frame.key_frame != (frames in keys)
                    ):
                        raise RunError("A decoded picture differs from the video schedule.")
                    frames += 1
                else:
                    if timestamp != samples * _AUDIO_CLOCK or samples >= duration_samples:
                        raise RunError("A decoded AAC frame is out of sync.")
                    # The last decoded AAC block may carry codec padding after the edit.
                    samples += min(frame.samples, duration_samples - samples)
    except (OSError, av.FFmpegError):
        raise RunError("Could not decode the MP4.") from None

    if frames != frame_count or samples != duration_samples:
        raise RunError("The decoded video or narration ended early.")
    return {
        "width": WIDTH,
        "height": HEIGHT,
        "fps": FPS,
        "frames": frames,
        "video_codec": "h264",
        "audio_codec": "aac",
        "sample_rate": sample_rate,
        "channels": 1,
        "duration_samples": samples,
        "video_hold_samples": frames * _SAMPLES_PER_FRAME - samples,
    }
