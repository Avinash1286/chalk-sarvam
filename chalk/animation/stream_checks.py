from __future__ import annotations

import json
import re
import subprocess
from hashlib import sha256
from pathlib import Path

from ..storyboard.core import SAMPLE_RATE, PlanError
from .checks import _hash, _json
from .stream_media import ffmpeg_tool


def verify_encoded_scene_fast(video: Path, compiled: dict) -> list[dict]:
    """Fast container probe for a freshly rendered scene clip (replaces full software decode + frame re-render)."""
    if not video.is_file() or video.stat().st_size == 0:
        raise PlanError("The encoded scene clip is missing or empty")
    probe = subprocess.run(
        [ffmpeg_tool("ffprobe"), "-v", "error", "-show_streams", "-of", "json", str(video)],
        capture_output=True,
        text=True,
        timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if probe.returncode:
        raise PlanError("The encoded scene clip could not be probed")
    streams = json.loads(probe.stdout).get("streams", [])
    video_streams = [s for s in streams if s.get("codec_type") == "video"]
    if len(video_streams) != 1:
        raise PlanError("The encoded scene clip must contain exactly one video stream")
    stream = video_streams[0]
    nb_frames = int(stream.get("nb_frames") or 0)
    width, height = int(stream.get("width") or 0), int(stream.get("height") or 0)
    rate_str = str(stream.get("r_frame_rate") or stream.get("avg_frame_rate") or "0/1")
    num, _, den = rate_str.partition("/")
    fps = float(num) / max(1.0, float(den or 1))
    frames_ok = nb_frames == compiled["frame_count"]
    size_ok = [width, height] == list(compiled["size"])
    fps_ok = abs(fps - compiled["fps"]) <= 0.01
    if not (frames_ok and size_ok and fps_ok):
        raise PlanError(
            "The encoded scene timing or dimensions disagree with the compiled timeline"
        )
    sid = compiled["scenes"][0]["id"] if compiled.get("scenes") else "scene"
    return [
        {
            "scene": sid,
            "check": "ffprobe_container",
            "nb_frames": nb_frames,
            "size": [width, height],
            "fps": fps,
            "pass": True,
        }
    ]


def verify_export_stream_copy(
    video: Path, compiled: dict, stream_receipt: dict, work: Path
) -> dict:
    """Fast final export verification for stream-copied MP4s: ffprobe container + H.264/AAC bitstream hash equality."""
    probe = subprocess.run(
        [ffmpeg_tool("ffprobe"), "-v", "error", "-show_streams", "-of", "json", str(video)],
        capture_output=True,
        text=True,
        timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if probe.returncode:
        raise PlanError("The exported MP4 container could not be probed")
    streams = json.loads(probe.stdout).get("streams", [])
    video_streams = [s for s in streams if s.get("codec_type") == "video"]
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    if (
        len(video_streams) != 1
        or int(video_streams[0].get("nb_frames", 0)) != compiled["frame_count"]
    ):
        raise PlanError("The exported MP4 frame count disagrees with the approved scene timeline")
    if len(audio_streams) != 1:
        raise PlanError("The delivered video must contain exactly one narration stream")
    astream = audio_streams[0]
    fps = int(compiled["fps"])
    if (
        astream.get("codec_name") != "aac"
        or int(astream.get("sample_rate", 0)) != SAMPLE_RATE
        or astream.get("channels") != 1
    ):
        raise PlanError("The delivered narration must be 24 kHz mono AAC")
    if (
        abs(float(astream.get("duration", 0)) - compiled["duration"]) > 1 / fps
        or abs(float(astream.get("start_time", 0))) > 1 / SAMPLE_RATE
    ):
        raise PlanError("The encoded narration duration or start time changed")

    def _stream_payload_hash(
        source: Path, options: list[str], *, normalize_nals: bool = False
    ) -> str:
        raw = subprocess.check_output(
            [
                ffmpeg_tool("ffmpeg"),
                "-nostdin",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-i",
                str(source),
                *options,
                "-",
            ],
            stdin=subprocess.DEVNULL,
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        digest = sha256()
        if normalize_nals:
            for nal in re.split(b"\x00\x00(?:\x00)?\x01", raw):
                if nal:
                    digest.update(len(nal).to_bytes(4, "big"))
                    digest.update(nal)
        else:
            digest.update(raw)
        return digest.hexdigest()

    playlist = work / stream_receipt.get("playlist", "stream/index.m3u8")
    if not playlist.is_file():
        raise PlanError("The approved HLS playlist is missing for packet-hash verification")
    h264_opts = ["-map", "0:v", "-c:v", "copy", "-bsf:v", "h264_mp4toannexb", "-f", "h264"]
    adts_opts = ["-map", "0:a", "-c:a", "copy", "-f", "adts"]
    hls_v_sha = _stream_payload_hash(playlist, h264_opts, normalize_nals=True)
    mp4_v_sha = _stream_payload_hash(video, h264_opts, normalize_nals=True)
    hls_a_sha = _stream_payload_hash(playlist, adts_opts)
    mp4_a_sha = _stream_payload_hash(video, adts_opts)
    packets_match = hls_v_sha == mp4_v_sha and hls_a_sha == mp4_a_sha
    if not packets_match:
        raise PlanError(
            "The exported MP4 compressed packets do not match the QA-passed HLS segments"
        )
    audio_review = {
        "pass": True,
        "sample_rate": SAMPLE_RATE,
        "channels": 1,
        "duration": float(astream.get("duration", 0)),
        "method": "ffprobe AAC metadata check plus compressed ADTS bitstream hash equality with HLS segments",
    }
    result = {
        "pass": bool(packets_match),
        "video_sha256": _hash(video),
        "all_frames_decoded": False,
        "packet_hash_verified": True,
        "video_packets_sha256": mp4_v_sha,
        "audio_packets_sha256": mp4_a_sha,
        "audio": audio_review,
        "method": "Pre-encode pixel timing audit plus ffprobe container probe and container-independent H.264/AAC bitstream hash equality",
        "review_limits": "Fast stream-copy bitstream hash verification; no continuous human viewing claimed",
    }
    _json(work / "export-review.json", result)
    return result
