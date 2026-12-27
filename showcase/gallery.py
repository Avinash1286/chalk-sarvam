"""Package only reviewed lessons for the public gallery. No worker or credentials."""

import hashlib
import io
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import av

HERE = Path(__file__).resolve().parent
PUBLIC_FIELDS = ("slug", "title", "language", "native", "topic")


def timestamp(ms: int) -> str:
    minutes, rest = divmod(ms, 60_000)
    return f"{minutes // 60:02}:{minutes % 60:02}:{rest // 1000:02}.{rest % 1000:03}"


def webvtt(cues: list[list], seconds: float) -> str:
    # The reviewed cues pair the original script with Saaras-aligned phrase
    # offsets. Keeping them here means packaging never reads private run data.
    lines = ["WEBVTT", ""]
    previous = 0
    for start, end, phrase in cues:
        if not previous <= start < end <= round(seconds * 1000):
            raise ValueError("Caption timing falls outside its own interval.")
        if not phrase.strip() or any(token in phrase for token in ("<", "-->", "\n", "\r")):
            raise ValueError("Expected a single plain caption.")
        lines.extend([f"{timestamp(start)} --> {timestamp(end)}", phrase, ""])
        previous = end
    if not previous:
        raise ValueError("Review the lesson captions before publishing.")
    return "\n".join(lines)


def excerpt(data: bytes, stop_frame: int, stop_sample: int) -> bytes:
    """Keep the first board and only complete AAC packets within its narration."""
    # FFmpeg reopens a real file to move the index ahead of the media payload.
    with TemporaryDirectory() as folder:
        output = Path(folder) / "clip.mp4"
        with (
            av.open(io.BytesIO(data)) as src,
            av.open(str(output), "w", options={"movflags": "+faststart"}) as dst,
        ):
            streams = {s.type: dst.add_stream_from_template(s) for s in src.streams}
            for packet in src.demux():
                if packet.pts is None:
                    continue
                if packet.stream.type == "video":
                    if packet.pts * packet.time_base * 25 >= stop_frame:
                        continue
                elif (packet.pts + packet.duration) * packet.time_base * 24000 > stop_sample:
                    continue
                packet.stream = streams[packet.stream.type]
                dst.mux(packet)
        return output.read_bytes()


def inspect(data: bytes, poster_frame: int) -> tuple[float, bytes]:
    with av.open(io.BytesIO(data)) as movie:
        video, audio = movie.streams.video[0], movie.streams.audio[0]
        if (
            len(movie.streams) != 2
            or (video.width, video.height, video.average_rate) != (1920, 1080, 25)
            or video.codec_context.name != "h264"
            or audio.codec_context.name != "aac"
            or audio.rate != 24000
            or abs(audio.duration * audio.time_base - video.duration * video.time_base) > 0.06
        ):
            raise ValueError("Expected the reviewed 1080p/25 H.264 and 24 kHz AAC lesson.")
        movie.seek(int(poster_frame / 25 / video.time_base), stream=video)
        image = next(f for f in movie.decode(video=0) if round(f.time * 25) == poster_frame)
        poster = io.BytesIO()
        image.reformat(width=960, height=540).to_image().save(
            poster, "JPEG", quality=90, subsampling=0, optimize=True
        )
        return float(video.duration * video.time_base), poster.getvalue()


def build(lessons: list[dict], sources: Path, out: Path) -> None:
    allowed = {"catalog.json"}
    for item in lessons:
        slug = item["slug"]
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or f"{slug}.mp4" in allowed:
            raise ValueError("Invalid or duplicate lesson slug.")
        allowed.update(f"{slug}.{ext}" for ext in ("mp4", "jpg", "vtt"))
    if not lessons or out.resolve() != out:
        raise ValueError("Expected a dedicated public gallery media directory.")
    out.mkdir(parents=True, exist_ok=True)
    for path in out.iterdir():
        if (
            path.name not in allowed
            or path.is_symlink()
            or not path.is_file()
            or path.stat().st_nlink != 1
        ):
            raise ValueError("Unexpected gallery contents. Rebuild the frontend first.")

    files = {}
    catalog = []
    for item in lessons:
        slug = item["slug"]
        path = sources / item["source"]
        if (
            not re.fullmatch(r"(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.mp4", item["source"])
            or path.resolve() != path
            or not path.is_file()
        ):
            raise ValueError(f"Missing or invalid reviewed movie for {slug}.")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise ValueError(f"Movie differs from the reviewed source for {slug}.")
        if "stop_frame" in item:
            data = excerpt(data, item["stop_frame"], item["stop_sample"])
        seconds, poster = inspect(data, item["poster_frame"])
        files[f"{slug}.mp4"] = data
        files[f"{slug}.jpg"] = poster
        files[f"{slug}.vtt"] = webvtt(item["captions_ms"], seconds).encode()
        catalog.append(
            {**{k: item[k] for k in PUBLIC_FIELDS}, "seconds": seconds, "captioned": True}
        )

    # Finish checking every source before writing any public bytes.
    files["catalog.json"] = json.dumps(catalog, ensure_ascii=False, indent=2).encode()
    for name, content in files.items():
        (out / name).write_bytes(content)


if __name__ == "__main__":
    items = json.loads((HERE / "lessons.json").read_bytes())
    build(items, HERE.parent / "outputs", HERE / "gallery-dist" / "media")
    print(f"Packaged {len(items)} gallery lessons with captions and posters.")
