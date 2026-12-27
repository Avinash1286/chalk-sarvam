import hashlib
import json
import wave

import av
import numpy as np
import pytest
from PIL import Image

from chalk.encode import encode_video
from showcase.gallery import HERE, PUBLIC_FIELDS, build, practice_for, webvtt


@pytest.fixture
def questions():
    return [
        {
            "question": "What enters the drop?",
            "choices": ["Light", "Air", "Water"],
            "answer": 0,
            "explanation": "A ray of sunlight enters the drop.",
            "from": 0,
            "to": 0,
        },
        {
            "question": "Where does the ray bend?",
            "choices": ["In the air", "At the surface", "At the centre"],
            "answer": 1,
            "explanation": "The ray bends as it crosses the surface.",
            "from": 0,
            "to": 0,
        },
    ]


def test_manifest_has_reviewable_native_cues():
    lessons = json.loads((HERE / "lessons.json").read_bytes())
    practice = json.loads((HERE / "practice.json").read_bytes())
    assert len({row["slug"] for row in lessons}) == len(lessons)
    assert practice.keys() == {row["slug"] for row in lessons}
    for item in lessons:
        assert all(item[field] for field in PUBLIC_FIELDS)
        assert len(bytes.fromhex(item["sha256"])) == 32
        track = webvtt(item["captions_ms"], item.get("stop_sample", 24_000 * 300) / 24_000)
        assert track.count(" --> ") == len(item["captions_ms"])
        assert len(practice_for(item, practice[item["slug"]])) == 2


def test_practice_uses_exact_inclusive_captions(questions):
    item = {"slug": "ray", "captions_ms": [[5, 90, "a"], [110, 210, "b"], [233, 355, "c"]]}
    questions[1].update({"from": 1, "to": 2})
    first, second = practice_for(item, questions)
    assert (first["startMs"], first["endMs"]) == (5, 90)
    assert second == {
        "question": questions[1]["question"],
        "choices": questions[1]["choices"],
        "answer": 1,
        "explanation": questions[1]["explanation"],
        "startMs": 110,
        "endMs": 355,
    }


@pytest.mark.parametrize(
    "change",
    [
        {"question": " "},
        {"explanation": None},
        {"choices": ["a", "b"]},
        {"choices": ["a", "b", "  "]},
        {"choices": ["a", "B", " b "]},
        {"choices": ["a", "é", "e\u0301"]},
        {"answer": False},
        {"answer": -1},
        {"answer": 3},
        {"from": True},
        {"from": -1},
        {"from": 1, "to": 0},
        {"to": 1.0},
        {"to": 2},
        {"private": "never publish"},
    ],
)
def test_invalid_practice_fails(change, questions):
    item = {"slug": "ray", "captions_ms": [[5, 90, "a"], [110, 210, "b"]]}
    questions[1].update(change)
    with pytest.raises(ValueError, match="ray question 2"):
        practice_for(item, questions)


def test_requires_two_questions(questions):
    item = {"slug": "ray", "captions_ms": [[5, 90, "a"]]}
    for invalid in (None, questions[:1], questions * 2):
        with pytest.raises(ValueError, match="two practice"):
            practice_for(item, invalid)


def test_missing_or_extra_practice_lesson_fails_before_packaging(tmp_path, questions):
    out = tmp_path / "media"
    for practice in ({}, {"ray": questions, "other": questions}, []):
        with pytest.raises(ValueError, match="exactly the reviewed lessons"):
            build([{"slug": "ray"}], tmp_path, out, practice=practice)
    assert not out.exists()


@pytest.mark.parametrize(
    "cues",
    [
        [],
        [[100, 1000, "one"], [900, 1900, "two"]],
        [[0, 2001, "late"]],
        [[0, 900, "<i>"]],
        [[0.5, 900, "fraction"]],
        [[False, 900, "boolean"]],
    ],
)
def test_invalid_caption_fails(cues):
    with pytest.raises(ValueError):
        webvtt(cues, 2)


def test_reject_unreviewed_media(tmp_path, questions):
    out = tmp_path / "public"
    item = {"slug": "safe", "source": "lesson.mp4", "sha256": "0" * 64}
    (tmp_path / "lesson.mp4").write_bytes(b"not the approved movie")
    for change in ({"slug": "../outside"}, {"source": "../lesson.mp4"}, {}):
        with pytest.raises(ValueError):
            build([{**item, **change}], tmp_path, out, practice={"safe": questions})
    assert not list(out.iterdir())
    (out / "unlisted.txt").touch()
    with pytest.raises(ValueError, match="Unexpected gallery"):
        build([item], tmp_path, out, practice={"safe": questions})


def packets(path, kind):
    with av.open(str(path)) as media:
        return [
            (p.pts, bytes(p)) for p in media.demux() if p.pts is not None and p.stream.type == kind
        ]


def test_gallery_copies_only_approved_data_and_cuts_complete_packets(tmp_path, questions):
    out = tmp_path / "media"
    src = tmp_path / "source.mp4"
    wav = tmp_path / "private.wav"
    with wave.open(str(wav), "wb") as voice:
        voice.setparams((1, 2, 24000, 0, "NONE", ""))
        voice.writeframes(bytes(24000 * 2))
    white = np.full((1080, 1920, 3), 255, dtype=np.uint8)
    encode_video(src, iter([white] + [None] * 24), wav, frame_count=25, threads=2)
    item = {
        "slug": "full",
        "source": src.name,
        "sha256": hashlib.sha256(src.read_bytes()).hexdigest(),
        "title": "Test",
        "native": "हिन्दी",
        "language": "Hindi",
        "topic": "Physics",
        "poster_frame": 11,
        "captions_ms": [[10, 400, "बूंद।"]],
        "private": "do not publish",
    }
    lessons = [item, dict(item, slug="short", stop_frame=12, stop_sample=11520)]
    practice = {"full": questions, "short": questions}
    with pytest.raises(ValueError, match="two practice"):
        build(lessons, tmp_path, out, practice={**practice, "short": []})
    assert not list(out.iterdir())
    build(lessons, tmp_path, out, practice=practice)
    full, short = json.loads((out / "catalog.json").read_bytes())
    assert full.keys() == short.keys() == {*PUBLIC_FIELDS, "captioned", "seconds", "practice"}
    assert full["practice"] == short["practice"] == practice_for(item, questions)
    assert (full["seconds"], short["seconds"]) == (1, 0.48)
    assert (out / "full.mp4").read_bytes() == src.read_bytes()
    clip = out / "short.mp4"
    data = clip.read_bytes()
    assert data.index(b"moov") < data.index(b"mdat")
    for kind in ("audio", "video"):
        actual = packets(clip, kind)
        assert actual and actual == packets(src, kind)[: len(actual)]
    with Image.open(out / "short.jpg") as poster:
        assert poster.size == (960, 540)
    assert "00:00:00.010 --> 00:00:00.400\nबूंद।" in (out / "short.vtt").read_text("utf8")
