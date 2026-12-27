"""Package only reviewed lessons for the public gallery. No worker or credentials."""

import hashlib
import io
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from unicodedata import normalize

import av

HERE = Path(__file__).resolve().parent
PUBLIC_FIELDS = ("slug", "title", "language", "native", "topic")
TRACK_CODES = {"English": "en", "Hindi": "hi"}


def source_digest(item: dict, questions: list[dict]) -> str:
    """Bind translated copy to the original language, ordered cues and graded questions."""
    source = [item["language"], item["captions_ms"], questions]
    raw = json.dumps(source, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def timestamp(ms: int) -> str:
    minutes, rest = divmod(ms, 60_000)
    return f"{minutes // 60:02}:{minutes % 60:02}:{rest // 1000:02}.{rest % 1000:03}"


def plain_line(text: object) -> bool:
    return (
        isinstance(text, str)
        and bool(text.strip())
        and not any(token in text for token in ("<", "-->", "\n", "\r", "\x00"))
    )


def webvtt(cues: list[list], seconds: float) -> str:
    # The reviewed cues pair the original script with Saaras-aligned phrase
    # offsets. Keeping them here means packaging never reads private run data.
    lines = ["WEBVTT", ""]
    previous = 0
    for start, end, phrase in cues:
        if type(start) is not int or type(end) is not int:
            raise ValueError("Expected caption times in whole milliseconds.")
        if not previous <= start < end <= round(seconds * 1000):
            raise ValueError("Caption timing falls outside its own interval.")
        if not plain_line(phrase):
            raise ValueError("Expected a single plain caption.")
        lines.extend([f"{timestamp(start)} --> {timestamp(end)}", phrase, ""])
        previous = end
    if not previous:
        raise ValueError("Review the lesson captions before publishing.")
    return "\n".join(lines)


def check_questions(slug: str, questions: list[dict], *, translated: bool) -> None:
    fields = {"question", "choices", "explanation"}
    if not translated:
        fields.update({"answer", "from", "to"})
    if not isinstance(questions, list) or len(questions) != 2:
        raise ValueError(f"Expected two practice questions for {slug}.")
    for number, row in enumerate(questions, 1):
        where = f"{slug} question {number}"
        if not isinstance(row, dict) or row.keys() != fields:
            raise ValueError(f"Unexpected practice fields for {where}.")
        choices = row["choices"]
        if not isinstance(choices, list) or len(choices) != 3:
            raise ValueError(f"Expected three choices for {where}.")
        for text in (row["question"], row["explanation"], *choices):
            if not plain_line(text):
                raise ValueError(f"Expected plain text for {where}.")
        if len({normalize("NFC", text.strip()).casefold() for text in choices}) != 3:
            raise ValueError(f"Expected distinct choices for {where}.")


def practice_for(item: dict, questions: list[dict]) -> list[dict]:
    """Resolve inclusive caption indices against the same cues used for the transcript."""
    slug, cues = item["slug"], item["captions_ms"]
    check_questions(slug, questions, translated=False)
    result = []
    for number, row in enumerate(questions, 1):
        where = f"{slug} question {number}"
        answer = row["answer"]
        if type(answer) is not int or not 0 <= answer < len(row["choices"]):
            raise ValueError(f"Invalid answer index for {where}.")
        first, last = row["from"], row["to"]
        if type(first) is not int or type(last) is not int or not 0 <= first <= last < len(cues):
            raise ValueError(f"Invalid caption range for {where}.")
        result.append(
            {
                "question": row["question"],
                "choices": row["choices"],
                "answer": answer,
                "explanation": row["explanation"],
                "startMs": cues[first][0],
                "endMs": cues[last][1],
            }
        )
    return result


def companion_language(item: dict) -> str:
    return "Hindi" if item["language"] == "English" else "English"


def translation_for(item: dict, questions: list[dict], entry: dict) -> dict:
    """Only translated copy can vary. Timing and grading come from the original lesson."""
    slug = item["slug"]
    if not isinstance(entry, dict) or entry.keys() != {
        "language",
        "sourceSha256",
        "captions",
        "practice",
    }:
        raise ValueError(f"Unexpected translation fields for {slug}.")
    language = companion_language(item)
    if entry["language"] != language:
        raise ValueError(f"Expected a {language} translation for {slug}.")
    if entry["sourceSha256"] != source_digest(item, questions):
        raise ValueError(f"Translation source changed for {slug}. Review before publishing.")
    captions = entry["captions"]
    if (
        not isinstance(captions, list)
        or len(captions) != len(item["captions_ms"])
        or not all(plain_line(line) for line in captions)
    ):
        raise ValueError(f"Expected one plain translation per caption for {slug}.")
    check_questions(slug, entry["practice"], translated=True)
    return {"language": language, "captions": captions, "practice": entry["practice"]}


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


def build(
    lessons: list[dict], sources: Path, out: Path, *, practice: dict, translations: dict
) -> None:
    allowed = {"catalog.json"}
    for item in lessons:
        slug = item["slug"]
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or f"{slug}.mp4" in allowed:
            raise ValueError("Invalid or duplicate lesson slug.")
        allowed.update(f"{slug}.{ext}" for ext in ("mp4", "jpg", "vtt"))
        allowed.add(f"{slug}.{TRACK_CODES[companion_language(item)]}.vtt")
    if not lessons or out.resolve() != out:
        raise ValueError("Expected a dedicated public gallery media directory.")
    slugs = {item["slug"] for item in lessons}
    if not isinstance(practice, dict) or practice.keys() != slugs:
        raise ValueError("Practice must cover exactly the reviewed lessons.")
    if not isinstance(translations, dict) or translations.keys() != slugs:
        raise ValueError("Translations must cover exactly the reviewed lessons.")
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
        questions = practice_for(item, practice[slug])
        translation = translation_for(item, practice[slug], translations[slug])
        code = TRACK_CODES[translation["language"]]
        translated_cues = [
            [start, end, line]
            for (start, end, _), line in zip(
                item["captions_ms"], translation["captions"], strict=True
            )
        ]
        files[f"{slug}.{code}.vtt"] = webvtt(translated_cues, seconds).encode()
        catalog.append(
            {
                **{k: item[k] for k in PUBLIC_FIELDS},
                "seconds": seconds,
                "captioned": True,
                "practice": questions,
                "translation": translation,
            }
        )

    # Finish checking every source before writing any public bytes.
    files["catalog.json"] = json.dumps(catalog, ensure_ascii=False, indent=2).encode()
    for name, content in files.items():
        (out / name).write_bytes(content)


if __name__ == "__main__":
    from showcase.build import reviewed_clip

    clip = reviewed_clip()
    items = json.loads((HERE / "lessons.json").read_bytes())
    practice = json.loads((HERE / "practice.json").read_bytes())
    translations = json.loads((HERE / "translations.json").read_bytes())
    build(
        items,
        HERE.parent / "outputs",
        HERE / "gallery-dist" / "media",
        practice=practice,
        translations=translations,
    )
    public = HERE / "gallery-dist"
    (public / "preview.mp4").write_bytes(clip)
    (public / "preview.vtt").write_bytes((HERE / "captions.vtt").read_bytes())
    print(f"Packaged {len(items)} gallery lessons with bilingual captions and practice questions.")
