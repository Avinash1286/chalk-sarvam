"""Publish independently reviewed scenes as one append-only, sample-aligned HLS event."""

import hashlib
import json
import shutil
import subprocess
import wave
from bisect import bisect_left
from collections.abc import Callable
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

import numpy as np

from ..encode import HEIGHT, WIDTH
from ..storyboard.core import SAMPLE_RATE, PlanError
from .atomic_file import write_atomic as _atomic

CLOCK = 90000
CLOCK_BASE = Fraction(1, CLOCK)
TARGET_SECONDS = 3


def ffmpeg_tool(name: str) -> str:
    """Resolve the worker's local FFmpeg installation before spawning a child."""
    executable = shutil.which(name)
    if not executable:
        raise PlanError(f"Install FFmpeg with {name} on the worker PATH, then restart the worker.")
    return executable


def _sha(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


@contextmanager
def prepare_aac(scene_wav: Path, output: Path):
    """Run a single AAC encoder alongside local alignment, never across leases."""
    cmd = [
        ffmpeg_tool("ffmpeg"),
        "-nostdin",
        "-y",
        "-v",
        "error",
        "-filter_threads",
        "1",
        "-i",
        str(scene_wav),
        "-map",
        "0:a:0",
        "-threads:a",
        "1",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        str(SAMPLE_RATE),
        "-movie_timescale",
        str(SAMPLE_RATE),
        str(output),
    ]
    with subprocess.Popen(
        cmd, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
    ) as process:
        try:
            yield
            if process.wait(timeout=120):
                raise PlanError("Could not prepare scene AAC")
        finally:
            if process.poll() is None:
                process.kill()


def _packet_times(packet, pts, dts, duration, stream):
    packet.stream = stream
    packet.time_base = CLOCK_BASE
    packet.pts, packet.dts, packet.duration = pts, dts, duration
    return packet


def _continue_transport(raw, counters):
    """Carry each MPEG-TS PID's four-bit continuity counter across independent muxers."""
    data = bytearray(raw)
    if len(data) % 188:
        raise PlanError("Incomplete MPEG-TS packet")
    if not data:
        return data
    packets = np.frombuffer(data, np.uint8).reshape(-1, 188)
    if not np.all(packets[:, 0] == 0x47):
        raise PlanError("Invalid MPEG-TS sync byte")
    pids = ((packets[:, 1].astype(np.uint16) & 31) << 8) | packets[:, 2]
    # Group just the packet offsets, preserving transmission order within
    # each PID. Only the continuity nibble of a non-null PID may change.
    order = np.argsort(pids, kind="stable")
    groups = pids[order]
    for indices in np.split(order, np.flatnonzero(groups[1:] != groups[:-1]) + 1):
        pid = int(pids[indices[0]])
        if pid == 0x1FFF:
            continue
        key = str(pid)
        headers = packets[indices, 3]
        advances = (headers >> 4) & 1
        if key not in counters:
            advances[0] = 0
        counts = (np.cumsum(advances, dtype=np.uint32) + counters.get(key, 0)) & 15
        counters[key] = int(counts[-1])
        packets[indices, 3] = (headers & 0xF0) | counts
    return data


def _check_opening(path: Path, fps: int, entry: dict) -> None:
    """Independently decode each early TS before offering an uncompleted scene."""
    import av

    with av.open(str(path), format="mpegts") as src:
        if len(src.streams.video) != 1 or len(src.streams.audio) != 1 or len(src.streams) != 2:
            raise PlanError("The opening needs one picture and one narration stream")
        video, audio = src.streams.video[0], src.streams.audio[0]
        if video.codec_context.name != "h264" or audio.codec_context.name != "aac":
            raise PlanError("Invalid opening codecs")
        video.codec_context.thread_count = 1
        pictures, sounds = 0, 0
        start = entry["start_frame"]
        first_sample = start * (SAMPLE_RATE // fps)
        first_packet = (first_sample + 1023) // 1024 if start else -1
        for frame in src.decode():
            if isinstance(frame, av.VideoFrame):
                expected = Fraction(start + pictures, fps)
                if (
                    (frame.width, frame.height) != (WIDTH, HEIGHT)
                    or frame.is_corrupt
                    or frame.key_frame != (pictures == 0)
                ):
                    raise PlanError("Invalid opening picture")
                pictures += 1
            else:
                # Exactly one negative AAC priming packet precedes the video.
                expected = Fraction((first_packet + sounds) * 1024, SAMPLE_RATE)
                if (
                    frame.sample_rate != SAMPLE_RATE
                    or frame.samples != 1024
                    or len(frame.layout.channels) != 1
                    or frame.is_corrupt
                ):
                    raise PlanError("Invalid opening narration")
                sounds += 1
            if frame.pts is None or frame.pts * frame.time_base != 1 + expected:
                raise PlanError("Invalid opening timestamps")
        if pictures != TARGET_SECONDS * fps or sounds != entry["audio_packets"]:
            raise PlanError("Incomplete opening media")


class IncrementalSceneStream:
    """Appendable HLS publisher that encodes AAC per scene and gates initial playlist publication on buffer."""

    def __init__(
        self, work: Path, scene_ids: list[str], fps: int, *, min_initial_buffer_seconds: float = 0.0
    ):
        self.work = Path(work)
        self.public = self.work / "stream"
        self.public.mkdir(parents=True, exist_ok=True)
        self.pending = self.work / "stream-pending"
        self.pending.mkdir(exist_ok=True)
        self.state_file = self.work / "stream-state.json"
        self.scene_ids = list(scene_ids)
        self.fps = fps
        self.min_initial_buffer_seconds = max(0.0, float(min_initial_buffer_seconds))
        self.lock = Lock()
        self._delivery_lock = Lock()
        self._delivered = 0
        if not self.scene_ids or CLOCK % fps or SAMPLE_RATE % fps:
            raise PlanError("HLS requires a nonempty, sample- and clock-aligned timeline")
        self.frame_ticks = CLOCK // fps
        self.samples_per_frame = SAMPLE_RATE // fps
        self.identity = {
            "version": 2,
            "mode": "incremental",
            "fps": fps,
            "scene_ids": self.scene_ids,
        }
        existing = (
            json.loads(self.state_file.read_text(encoding="utf-8"))
            if self.state_file.exists()
            else None
        )
        if existing and existing.get("input") != self.identity:
            raise PlanError("The saved incremental HLS event belongs to different scenes")
        self.records: dict[str, dict] = existing["records"] if existing else {}
        # The head may be delivered, but it never counts as a finished scene
        # for playback forecasting, checkpoint recovery or final assembly.
        self._opening = existing.get("opening") if existing else None
        self.audio_meta: dict[str, dict] = existing.get("audio", {}) if existing else {}
        self._scene_audio: dict[int, dict] = {}
        self._verify_objects()

    def _ordered(self):
        ordered = []
        for i in range(len(self.scene_ids)):
            if str(i) not in self.records:
                break
            ordered.append(self.records[str(i)])
        return ordered

    def _visible(self):
        return [self._opening] if self._opening else self._ordered()

    def _verify_objects(self):
        import re

        records = self.records
        if self._opening:
            if "0" in records or not 1 <= len(self._opening["segments"]) <= 3:
                raise PlanError("Invalid opening checkpoint")
            records = {**records, "0": self._opening}
        for key, record in records.items():
            index = int(key)
            if not 0 <= index < len(self.scene_ids):
                raise PlanError("Invalid HLS scene checkpoint")
            for part, entry in enumerate(record["segments"]):
                name = entry["file"]
                if not re.fullmatch(rf"s{index + 1:02d}-{part:04d}-[0-9a-f]{{16}}\.ts", name):
                    raise PlanError("Invalid HLS segment name")
                file = (self.public if "continuity" in record else self.pending) / name
                if not file.is_file() or file.is_symlink() or _sha(file) != entry["sha256"]:
                    raise PlanError("An approved HLS segment is missing or changed")

    def register_scene_audio(
        self, index: int, scene_wav: Path, aligned_scene: dict, *, prepared: Path | None = None
    ) -> None:
        """Encode one scene's silent-bounded WAV to AAC and register its timeline bounds."""
        import av

        if not 0 <= index < len(self.scene_ids):
            raise PlanError("Unknown HLS scene")
        if aligned_scene["id"] != self.scene_ids[index] or aligned_scene["frame_count"] < 1:
            raise PlanError("Scene audio metadata disagrees with storyboard")
        scene_wav = Path(scene_wav)
        frame_count = int(aligned_scene["frame_count"])
        expected_samples = frame_count * self.samples_per_frame
        start_sample = int(aligned_scene["start_sample"])
        if start_sample % self.samples_per_frame != 0:
            raise PlanError("Scene audio start_sample is not frame-aligned")
        start_frame = start_sample // self.samples_per_frame
        with wave.open(str(scene_wav), "rb") as wav:
            if (wav.getnframes(), wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (
                expected_samples,
                SAMPLE_RATE,
                1,
                2,
            ):
                raise PlanError("Scene WAV must match 24 kHz mono PCM frame count")
        wav_sha = _sha(scene_wav)
        if aligned_scene.get("wav_sha256", wav_sha) != wav_sha:
            raise PlanError("Scene WAV differs from the aligned narration")
        m4a = self.work / f"stream-audio-s{index + 1:02d}.m4a"
        key = str(index)
        with self.lock:
            prev = self.audio_meta.get(key)
            frozen = key in self.records or (index == 0 and self._opening is not None)
            if frozen and (
                not prev
                or prev["wav_sha256"] != wav_sha
                or prev["frame_count"] != frame_count
                or prev["start_frame"] != start_frame
            ):
                raise PlanError(
                    f"{self.scene_ids[index]}: the saved narration differs from approved HLS media"
                )
            if (
                prev
                and prev["wav_sha256"] == wav_sha
                and m4a.is_file()
                and _sha(m4a) == prev["aac_sha256"]
            ):
                aac_sha = prev["aac_sha256"]
            else:
                aac_sha = None
        if prepared is not None:
            aac_sha = _sha(prepared)
            if (
                aligned_scene.get("wav_sha256") != wav_sha
                or aligned_scene.get("aac_sha256") != aac_sha
                or (frozen and aac_sha != prev["aac_sha256"])
            ):
                raise PlanError("Prepared AAC differs from the aligned narration")
            m4a = prepared
        elif aac_sha is None:
            tmp = m4a.with_suffix(".tmp.m4a")
            with prepare_aac(scene_wav, tmp):
                pass
            aac_sha = _sha(tmp)
            if frozen and aac_sha != prev["aac_sha256"]:
                tmp.unlink(missing_ok=True)
                raise PlanError(
                    f"{self.scene_ids[index]}: could not reproduce the approved AAC narration"
                )
            tmp.replace(m4a)

        if aligned_scene.get("aac_sha256", aac_sha) != aac_sha:
            raise PlanError("Scene AAC differs from the aligned narration")
        with av.open(str(m4a)) as encoded:
            if len(encoded.streams) != 1 or len(encoded.streams.audio) != 1:
                raise PlanError("Expected a single AAC narration track")
            audio_stream = encoded.streams.audio[0]
            codec = audio_stream.codec_context
            if (
                audio_stream.time_base != Fraction(1, SAMPLE_RATE)
                or codec.name != "aac"
                or codec.rate != SAMPLE_RATE
                or codec.channels != 1
            ):
                raise PlanError("Unexpected AAC clock")
            raw_frames = [
                (pkt.pts, pkt.duration, bytes(pkt))
                for pkt in encoded.demux(audio_stream)
                if pkt.dts is not None
            ]
        if not raw_frames or raw_frames[0][0] != -1024:
            raise PlanError("Unrecognized per-scene AAC encoder priming")
        if (len(raw_frames) - 1) * 1024 != expected_samples or any(
            pts != (i - 1) * 1024 or duration != 1024
            for i, (pts, duration, _) in enumerate(raw_frames)
        ):
            raise PlanError("Scene AAC packet sequence differs from the aligned timeline")
        # Scene 0 keeps the single encoder priming frame (-1024). Later scenes begin and end
        # in pure silence and are padded to exact 1024-sample multiples, so drop their priming frame.
        shifted = []
        for pts, dur, payload in raw_frames:
            if index > 0 and pts < 0:
                continue
            if pts >= expected_samples:
                continue
            shifted.append((start_sample + pts, dur, payload))
        audio_pts = [f[0] for f in shifted]
        with self.lock:
            self._scene_audio[index] = {
                "start_frame": start_frame,
                "frame_count": frame_count,
                "start_sample": start_sample,
                "end_sample": start_sample + expected_samples,
                "m4a": m4a,
                "aac_sha256": aac_sha,
                "frames": shifted,
                "pts": audio_pts,
            }
            self.audio_meta[key] = {
                "scene_id": self.scene_ids[index],
                "start_frame": start_frame,
                "frame_count": frame_count,
                "wav_sha256": wav_sha,
                "aac_sha256": aac_sha,
            }

    def approved_video_sha256(self, index: int):
        with self.lock:
            return self.records.get(str(index), {}).get("source_sha256")

    def _commit(self):
        ordered = self._visible()
        complete = not self._opening and len(ordered) == len(self.scene_ids)
        counters, consumed = {}, []
        lines = [
            "#EXTM3U",
            "#EXT-X-VERSION:6",
            f"#EXT-X-TARGETDURATION:{TARGET_SECONDS}",
            "#EXT-X-MEDIA-SEQUENCE:0",
            "#EXT-X-PLAYLIST-TYPE:EVENT",
            "#EXT-X-INDEPENDENT-SEGMENTS",
            "#EXT-X-START:TIME-OFFSET=0",
        ]
        for record in ordered:
            if "continuity" in record:
                counters = dict(record["continuity"])
            else:
                finalized = []
                for entry in record["segments"]:
                    raw = self.pending / entry["file"]
                    data = _continue_transport(raw.read_bytes(), counters)
                    checksum = hashlib.sha256(data).hexdigest()
                    prefix = entry["file"].rsplit("-", 1)[0]
                    name = f"{prefix}-{checksum[:16]}.ts"
                    _atomic(self.public / name, data)
                    finalized.append({**entry, "file": name, "sha256": checksum})
                    consumed.append(raw)
                record.update(segments=finalized, continuity=dict(counters))
            for entry in record["segments"]:
                lines.extend([f"#EXTINF:{entry['frame_count'] / self.fps:.9f},", entry["file"]])
        if complete:
            lines.append("#EXT-X-ENDLIST")
        playlist = self.public / "index.m3u8"
        content = ("\n".join(lines) + "\n").encode("ascii")
        previous = playlist.read_bytes() if playlist.exists() else b""
        if previous and (not ordered or not content.startswith(previous)):
            raise PlanError("The published HLS prefix would change")
        state = {"input": self.identity, "audio": self.audio_meta, "records": self.records}
        if self._opening:
            state["opening"] = self._opening
        _atomic(self.state_file, json.dumps(state, sort_keys=True).encode("utf-8"))
        buffered_seconds = sum(r["frame_count"] for r in ordered) / self.fps
        playlist_ready = (
            bool(previous) or complete or buffered_seconds >= self.min_initial_buffer_seconds
        )
        if ordered and playlist_ready and content != previous:
            _atomic(playlist, content)
        for raw in consumed:
            raw.unlink(missing_ok=True)

    def _mux_group(
        self, video_packets, video_in, audio_in, index, part, first_frame, audio_info, tmp
    ):
        import av

        start = audio_info["start_frame"] + first_frame
        stop = start + len(video_packets)
        pts_list = audio_info["pts"]
        frames = audio_info["frames"]
        audio_lo = 0 if first_frame == 0 else bisect_left(pts_list, start * self.samples_per_frame)
        audio_hi = bisect_left(pts_list, stop * self.samples_per_frame)
        grouped = []
        with av.open(str(tmp), mode="w", format="mpegts", options={"mpegts_copyts": "1"}) as out:
            video_out = out.add_stream_from_template(video_in)
            audio_out = out.add_stream_from_template(audio_in)
            for i, pkt in enumerate(video_packets):
                pts = CLOCK + (start + i) * self.frame_ticks
                grouped.append((pts, _packet_times(pkt, pts, pts, self.frame_ticks, video_out)))
            for pts, duration, payload in frames[audio_lo:audio_hi]:
                ticks = CLOCK + round(Fraction(pts * CLOCK, SAMPLE_RATE))
                pkt = _packet_times(
                    av.Packet(payload),
                    ticks,
                    ticks,
                    round(Fraction(duration * CLOCK, SAMPLE_RATE)),
                    audio_out,
                )
                grouped.append((ticks, pkt))
            for _, pkt in sorted(grouped, key=lambda item: item[0]):
                out.mux(pkt)
        checksum = _sha(tmp)
        name = f"s{index + 1:02d}-{part:04d}-{checksum[:16]}.ts"
        return {
            "file": name,
            "sha256": checksum,
            "frame_count": len(video_packets),
            "start_frame": start,
            "audio_packets": audio_hi - audio_lo,
        }

    def approve(self, index: int, video: Path, *, opening: bool = False):
        """Accept one QA-passed silent H.264 scene MP4 and publish contiguous prefix immediately."""
        import av

        if not 0 <= index < len(self.scene_ids) or (opening and index != 0):
            raise PlanError("Unknown HLS scene")
        key, source_sha = str(index), _sha(Path(video))
        with self.lock:
            old = self._opening if opening else self.records.get(key)
            if old and (not opening or old["source_sha256"] == source_sha):
                if old["source_sha256"] != source_sha:
                    raise PlanError("An approved HLS scene changed after its checkpoint")
                return
            audio_info = self._scene_audio.get(index)
        if audio_info is None:
            raise PlanError(
                f"Scene {self.scene_ids[index]} audio must be registered before HLS approval"
            )
        with TemporaryDirectory(dir=self.work, prefix=".hls-") as scratch:
            stage = Path(scratch)
            entries, packets = [], []
            first_frame = 0
            with av.open(str(video)) as encoded, av.open(str(audio_info["m4a"])) as audio:
                track = encoded.streams.video[0]
                if track.codec_context.name != "h264" or encoded.streams.audio:
                    raise PlanError("HLS requires one H.264 scene picture track")
                config = hashlib.sha256(track.codec_context.extradata).hexdigest()
                for packet in encoded.demux(track):
                    if packet.dts is None:
                        continue
                    position = first_frame + len(packets)
                    if (
                        packet.pts != packet.dts
                        or packet.pts * packet.time_base * self.fps != position
                    ):
                        raise PlanError(
                            "The HLS scene must use consecutive frame timestamps without B-frame reordering"
                        )
                    if packet.is_keyframe and packets:
                        entries.append(
                            self._mux_group(
                                packets,
                                track,
                                audio.streams.audio[0],
                                index,
                                len(entries),
                                first_frame,
                                audio_info,
                                stage / str(len(entries)),
                            )
                        )
                        first_frame += len(packets)
                        packets = []
                    if not packets and not packet.is_keyframe:
                        raise PlanError("The HLS scene does not start at a keyframe")
                    packets.append(packet)
                    if len(packets) > TARGET_SECONDS * self.fps:
                        raise PlanError("The HLS scene exceeds the fixed keyframe interval")
                if packets:
                    entries.append(
                        self._mux_group(
                            packets,
                            track,
                            audio.streams.audio[0],
                            index,
                            len(entries),
                            first_frame,
                            audio_info,
                            stage / str(len(entries)),
                        )
                    )
            count = sum(s["frame_count"] for s in entries)
            if opening:
                if (
                    not 1 <= len(entries) <= 3
                    or count != len(entries) * TARGET_SECONDS * self.fps
                    or count >= audio_info["frame_count"]
                    or audio_info["start_frame"] != 0
                ):
                    raise PlanError("An opening needs complete GOPs of a longer scene")
                _check_opening(stage / str(len(entries) - 1), self.fps, entries[-1])
            elif count != audio_info["frame_count"]:
                raise PlanError("Encoded scene duration differs from the approved timeline")
            record = {
                "scene_id": self.scene_ids[index],
                "source_sha256": source_sha,
                "h264_config": config,
                "frame_count": count,
                "segments": entries,
            }
            with self.lock:
                if key in self.records:
                    if self.records[key]["source_sha256"] != source_sha:
                        raise PlanError("Conflicting concurrent HLS scene approvals")
                    return
                if any(r["h264_config"] != config for r in self.records.values()):
                    raise PlanError("The encoded scenes have different H.264 configuration")
                previous = self._opening["segments"] if self._opening and index == 0 else []
                if opening and len(entries) != len(previous) + 1:
                    raise PlanError("Opening segments must be approved consecutively")
                if previous:
                    # The second mux must prove that the full scene starts with
                    # the exact H.264/AAC prefix already handed to the player.
                    if self._opening["h264_config"] != config or len(entries) < len(previous):
                        raise PlanError("The approved opening changed")
                    counters = {}
                    for part, approved in enumerate(previous):
                        raw = _continue_transport((stage / str(part)).read_bytes(), counters)
                        if approved["sha256"] != hashlib.sha256(raw).hexdigest():
                            raise PlanError("The approved opening changed")
                    self._verify_objects()
                for n, entry in enumerate(entries):
                    (stage / str(n)).replace(self.pending / entry["file"])
                if opening:
                    self._opening = record
                else:
                    if index == 0:
                        self._opening = None
                    self.records[key] = record
                self._commit()

    def publish_ready(self, on_segment: Callable[[int, bytes, float], None]) -> int:
        """Deliver the contiguous approved prefix once per publisher, in global HLS order.

        The callback acknowledges a segment by returning. On failure only its
        unacknowledged index remains pending. Do not hold the approval lock
        during network transfers or while waiting on upload backpressure.
        """
        with self._delivery_lock:
            with self.lock:
                if not (self.public / "index.m3u8").is_file():
                    return 0
                entries = [part for scene in self._visible() for part in scene["segments"]]
            first = self._delivered
            for index in range(first, len(entries)):
                entry = entries[index]
                path = self.public / entry["file"]
                if path.is_symlink() or not path.is_file():
                    raise PlanError("An approved HLS segment is missing or changed")
                data = path.read_bytes()
                if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                    raise PlanError("An approved HLS segment is missing or changed")
                on_segment(index, data, entry["frame_count"] / self.fps)
                self._delivered += 1
            return self._delivered - first

    def finish(self, output: Path) -> dict:
        """Stream-copy all approved HLS packets into a fast-start, gapless MP4 and hash packets."""
        import av

        with self.lock:
            ordered = self._ordered()
            if len(ordered) != len(self.scene_ids):
                raise PlanError("The final MP4 requires every approved scene in order")
            self._verify_objects()
            total_samples = sum(r["frame_count"] for r in ordered) * self.samples_per_frame
        segments = [segment for r in ordered for segment in r["segments"]]
        output = Path(output)
        tmp = output.with_suffix(".remux.mp4")
        v_hash, a_hash = hashlib.sha256(), hashlib.sha256()
        v_count, a_count = 0, 0
        with av.open(
            str(tmp),
            "w",
            format="mp4",
            options={"movflags": "+faststart", "movie_timescale": str(SAMPLE_RATE)},
        ) as out:
            tracks = {}
            for segment in segments:
                with av.open(str(self.public / segment["file"]), format="mpegts") as src:
                    if not tracks:
                        for kind in ("video", "audio"):
                            original = next(s for s in src.streams if s.type == kind)
                            tracks[kind] = out.add_stream_from_template(original)
                    for pkt in src.demux():
                        if pkt.dts is None:
                            continue
                        kind = pkt.stream.type
                        if pkt.time_base != CLOCK_BASE:
                            raise PlanError("Unexpected MPEG-TS packet clock")
                        pts, dts = pkt.pts - CLOCK, pkt.dts - CLOCK
                        # The HLS prefix carries a single negative priming packet.
                        # Check the source clock before remux can normalize a gap.
                        expected = (
                            v_count * self.frame_ticks
                            if kind == "video"
                            else round(Fraction((a_count - 1) * 1024 * CLOCK, SAMPLE_RATE))
                        )
                        if pts != expected or dts != expected:
                            raise PlanError("Nonconsecutive approved packet timestamps")
                        duration = (
                            self.frame_ticks
                            if kind == "video"
                            else min(
                                round(Fraction(1024 * CLOCK, SAMPLE_RATE)),
                                round(Fraction(total_samples * CLOCK, SAMPLE_RATE)) - pts,
                            )
                        )
                        raw_bytes = bytes(pkt)
                        if kind == "video":
                            v_hash.update(raw_bytes)
                            v_count += 1
                        else:
                            a_hash.update(raw_bytes)
                            a_count += 1
                        out.mux(_packet_times(pkt, pts, dts, duration, tracks[kind]))
        if (
            v_count * self.samples_per_frame != total_samples
            or (a_count - 1) * 1024 != total_samples
        ):
            raise PlanError("Incomplete approved H.264 or AAC packet sequence")
        tmp.replace(output)
        return {
            "playlist": "stream/index.m3u8",
            "mode": "incremental",
            "mux": "stream copy of approved MPEG-TS audio and video packets",
            "scene_count": len(ordered),
            "segment_count": len(segments),
            "scenes": ordered,
            "audio": self.audio_meta,
            "video_packet_count": v_count,
            "audio_packet_count": a_count,
            "video_packets_sha256": v_hash.hexdigest(),
            "audio_packets_sha256": a_hash.hexdigest(),
            "mp4_sha256": _sha(output),
        }
