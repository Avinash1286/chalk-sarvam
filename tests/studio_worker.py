"""Offline provider worker for the Studio Chrome test, on a dedicated local queue.

Run python -m tests.studio_worker instead of the paid worker. Only the two
30-second questions in LESSONS are supported. Test pulses exercise recording
and playback. The encoder, Convex and browser use their real paths.
"""

import base64
import io
import json
import wave
from contextlib import chdir
from functools import cache, partial
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from chalk import pruna, speech, worker
from chalk.alignment import SAMPLE_RATE
from chalk.control import origin
from chalk.models import CEREBRAS_ENDPOINT, chat_endpoint
from chalk.paid import STT, TTS
from chalk.sarvam import ENDPOINT
from tests.plan_stream import plan_response
from tests.storyboard_fixtures import direction, selectors
from tests.test_assets import C_KEY, P_KEY, S_KEY, answer

QUESTION = "आयत का क्षेत्रफल कैसे निकालते हैं?"
LESSONS = {
    "What is one quarter?": {
        "Four equal parts": [
            "Imagine splitting a square into four equal pieces, like these four tiles.",
            "Each piece has the same area, so every child gets a fair share of the whole square.",
        ],
        "One quarter": [
            "Choose just one tile from the four equal pieces that make up our square.",
            "That tile is one quarter of the whole, no matter which of the four we pick.",
        ],
    },
    QUESTION: {
        "तीन खाने": [
            "इस आयत का क्षेत्रफल जानने के लिए इसे एक जैसे छोटे वर्गों से भरते हैं।",
            "ऊपर की कतार में तीन खाने हैं और हर खाने में एक वर्ग समाता है।",
        ],
        "दो कतारें": [
            "नीचे भी तीन वर्ग रखिए तो पूरा आयत भर जाता है।",
            "दो कतारों में तीन तीन वर्ग हैं इसलिए आयत का क्षेत्रफल छह वर्ग इकाई है।",
        ],
    },
}
# Each board has its own heading, dimensions and count of colored cells.
GRIDS = {
    "Four equal parts": (2, 2, 4),
    "One quarter": (2, 2, 1),
    "तीन खाने": (3, 1, 3),
    "दो कतारें": (3, 2, 6),
}
PHRASES = {title: lines for lesson in LESSONS.values() for title, lines in lesson.items()}


def question_wav():
    # Supply a distinctive non-silent signal through Chrome's fake microphone.
    t = np.arange(SAMPLE_RATE * 2) / SAMPLE_RATE
    return speech.write_wav((5000 * np.sin(t * 480 * 2 * np.pi)).astype("<i2").tobytes())


def dictation(request):
    assert str(request.url) == STT and request.method == "POST"
    assert b'name="language_code"\r\n\r\nhi-IN' in request.content
    assert b'filename="question.wav"' in request.content
    with wave.open(io.BytesIO(request.content[request.content.index(b"RIFF") :])) as wav:
        assert wav.getparams()[:3] == (1, 2, 16000)
        samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
        assert len(samples) >= 16000 and np.any(samples)
    return httpx.Response(200, json={"transcript": QUESTION})


def heading_font(title):
    if title.isascii():
        return ImageFont.load_default(64)
    for font in ("Nirmala.ttc", "NotoSansDevanagari-Regular.ttf", "Kohinoor.ttc"):
        try:
            return ImageFont.truetype(font, 64)
        except OSError:
            continue
    raise RuntimeError("Install a Devanagari font for the Hindi board fixture.")


def board(title):
    cols, rows, colored = GRIDS[title]
    image = Image.new("RGB", pruna.SIZE, "white")
    draw = ImageDraw.Draw(image)
    draw.text((768, 60), title.upper(), anchor="mt", font=heading_font(title), fill="black")
    for i in range(cols * rows):
        x = 768 - 140 * cols + 280 * (i % cols)
        y = 490 - 140 * rows + 280 * (i // cols)
        color = "#f3a66b" if cols == 2 else "#62c2da"
        draw.rectangle((x, y, x + 267, y + 267), color if i < colored else "white", "black", 7)
    data = io.BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


@cache
def probe(title):
    # A unique PCM pulse per scene lets the mock STT recognize concurrent uploads.
    t = np.arange(SAMPLE_RATE) / SAMPLE_RATE
    wave = np.sin(t * (240 + list(GRIDS).index(title) * 40) * 2 * np.pi)
    pulse = (wave * np.maximum(0, 1 - 8 * t) * 700).astype("<i2").tobytes()
    return speech.write_wav(pulse * 15)


def plan(topic):
    lesson = LESSONS[topic]
    return {
        "title": topic.rstrip("?"),
        "lesson_arc": {
            "learner_level": "Beginner",
            "aha_sentence": list(lesson.values())[-1][-1],
            "core_misconception": "",
            "running_example": "Equal tiles on a board",
            "analogy_map": "",
        },
        "hook_object": "A square tile",
        "visual_conventions": ["One grid of equal square tiles."],
        "heading_placement": {"alignment": "center", "user_quote": ""},
        "scenes": [
            {
                "title": title,
                "micro_idea": phrases[-1],
                "opens_on": "Square grid",
                "handoff_question": "",
                "visual_topology": "Fill the grid with tiles.",
                "story_role": "worked_example",
                "target_words": 33,
                "claims_risk": "low",
            }
            for title, phrases in lesson.items()
        ],
    }


def fixture(request):
    url = str(request.url)
    if url in (ENDPOINT, CEREBRAS_ENDPOINT):
        body = json.loads(request.content)
        assert url == chat_endpoint(body["model"])
        content = body["messages"][1]["content"]
        match body["response_format"]["json_schema"]["name"]:
            case "lesson_plan":
                brief = json.loads(content)
                if brief["topic"].startswith("What is one quarter?\n"):
                    assert "Learning path: Fractions by sharing" in brief["chapter_context"]
                    assert "Learning path:" not in brief["topic"]
                    brief["topic"] = "What is one quarter?"
                if brief["target_seconds"] == 30 and brief["topic"] in LESSONS:
                    proposal = plan(brief["topic"])
                    if "notes" in brief:
                        assert brief["notes"]["mode"] == "teach"
                        for scene, concept in zip(
                            proposal["scenes"], brief["notes"]["concepts"], strict=True
                        ):
                            scene["source_ids"] = [concept["id"]]
                    assert body["stream"]
                    return plan_response(proposal)
            case "Annotation" | "SelectorPatch":
                return answer(selectors(body))
            case "SceneDirection":
                scene = json.loads(content)["task"]["scene_plan"]
                title = scene["title"]
                cols, rows, colored = GRIDS[title]
                color = "#f3a66b" if cols == 2 else "#62c2da"
                x = 500 - 91 * cols
                y = 567 - 162 * rows
                return answer(
                    direction(
                        scene,
                        PHRASES[title],
                        [
                            ("One square tile on the left.", color, (x, y, 174, 310)),
                            (
                                "Equal square tiles completing the grid.",
                                color if colored > 1 else "#FFFFFF",
                                (x + 182, y, 182 * (cols - 1) - 8, 324 * rows - 14),
                            ),
                        ],
                    ),
                    model=body["model"],
                )
    if url == TTS:
        body = json.loads(request.content)
        script = body["text"]
        title = next(k for k, v in PHRASES.items() if " ".join(v) == script)
        assert body["language_code"] == ("en-IN" if title.isascii() else "hi-IN")
        return httpx.Response(200, json={"audios": [base64.b64encode(probe(title)).decode()]})
    if url == STT:
        title = next(k for k in PHRASES if probe(k) in request.content)
        lang = b"en-IN" if title.isascii() else b"hi-IN"
        assert b'name="language_code"\r\n\r\n' + lang in request.content
        words = " ".join(PHRASES[title]).split()
        step = 15 / len(words)
        return httpx.Response(
            200,
            json={
                "words": [
                    {"text": word, "start": i * step, "end": (i + 0.9) * step}
                    for i, word in enumerate(words)
                ]
            },
        )
    if url == pruna.ENDPOINT:
        composition = json.loads(json.loads(request.content)["input"]["prompt"])["composition"]
        title = next(k for k in GRIDS if f"“{k.upper()}”" in composition)
        return httpx.Response(201, json={"id": str(list(GRIDS).index(title))})
    if url.startswith(pruna.ENDPOINT + "/status/"):
        pid = url.rsplit("/", 1)[1]
        return httpx.Response(
            200, json={"status": "succeeded", "output": f"/v1/predictions/delivery/{pid}.png"}
        )
    if url.startswith(pruna.ENDPOINT + "/delivery/"):
        title = list(GRIDS)[int(url.rsplit("/", 1)[1].removesuffix(".png"))]
        return httpx.Response(200, content=board(title), headers={"Content-Type": "image/png"})
    raise AssertionError("Unsupported offline fixture request")


def _checks(i):
    checks = [
        [
            (
                "Which split gives fair shares?",
                "Four equal areas",
                ["One large and three small", "Any four pieces"],
                "Each child must get the same area.",
            ),
            (
                "A square has four equal tiles. How much is one?",
                "One quarter",
                ["Half", "All of it"],
                "The tile covers one of four equal areas.",
            ),
        ],
        [
            (
                "Two quarter tiles cover how much?",
                "One half",
                ["One quarter", "Three quarters"],
                "Pair two of four tiles to cover half.",
            ),
            (
                "How many quarters make half a pizza?",
                "Two",
                ["One", "Three"],
                "Two matching pairs form the whole pizza.",
            ),
        ],
        [
            (
                "How could you quarter a rectangle?",
                "Halve each half",
                ["Remove a corner", "Halve it once"],
                "A second equal split produces four equal areas.",
            ),
            (
                "How many of eight equal plots cover a quarter?",
                "Two plots",
                ["One plot", "Four plots"],
                "Four pairs of plots make the whole garden.",
            ),
        ],
    ]
    return {
        kind: dict(
            scenario="Use a square of paper.",
            question=q,
            correct_answer_text=c,
            wrong_answer_texts=d,
            explanation=e,
        )
        for kind, (q, c, d, e) in zip(("diagnostic", "practice"), checks[i], strict=True)
    }


def outline(request):
    body = json.loads(request.content)
    if body["response_format"]["json_schema"]["name"] == "learning_path":
        learner = json.loads(body["messages"][1]["content"])
        assert learner["language"] == "English" and learner["script"] == "Latin"
        return answer(
            {
                "title": "Fractions by sharing",
                "chapters": [
                    {
                        **_checks(0),
                        "title": "What is one quarter?",
                        "objective": "Divide a square equally among four friends.",
                    },
                    {
                        **_checks(1),
                        "title": "Combine two quarters",
                        "objective": "Show how two tiles cover half the square.",
                    },
                    {
                        **_checks(2),
                        "title": "Share a new shape",
                        "objective": "Find a quarter of a rectangular garden.",
                    },
                ],
            }
        )
    if body["response_format"]["json_schema"]["name"] == "notes_practice":
        return answer(
            {
                "c1": {
                    "question": "How many equal pieces form this square?",
                    "correct": "Four",
                    "distractors": ["Two", "Eight"],
                    "explanation": "The square is divided into four equal parts.",
                    "evidence": 1,
                },
                "c2": {
                    "question": "What fraction is one of the four equal pieces?",
                    "correct": "One quarter",
                    "distractors": ["One half", "One eighth"],
                    "explanation": "Each piece is one of four equal parts.",
                    "evidence": 1,
                },
            }
        )
    assert body["response_format"]["json_schema"]["name"] == "notes_outline"
    assert "square" in body["messages"][1]["content"]
    concepts = [
        {
            "title": "Equal parts",
            "summary": "Split a square into four equal pieces.",
            "sources": [1],
            "prerequisites": [],
        },
        {
            "title": "A quarter",
            "summary": "One of these pieces is a quarter.",
            "sources": [2],
            "prerequisites": [1],
        },
    ]
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": json.dumps({"concepts": concepts})},
                }
            ]
        },
    )


def main():
    env = worker.settings()
    for setting in ("CHALK_CONVEX_URL", "CHALK_CONVEX_SITE"):
        if origin(env[setting])[1] not in ("localhost", "127.0.0.1", "::1"):
            raise SystemExit("Studio tests require a separate loopback Convex instance.")
    # Keep real control-plane HTTP. Only the generation client gets mock responses.
    http = SimpleNamespace(
        Timeout=httpx.Timeout, Client=partial(httpx.Client, transport=httpx.MockTransport(fixture))
    )
    with (
        TemporaryDirectory() as tmp,
        chdir(tmp),
        patch.object(worker, "httpx", http),
        patch.object(
            worker,
            "start_analysis",
            partial(worker.start_analysis, transport=httpx.MockTransport(outline)),
        ),
        patch.object(
            worker,
            "start_dictation",
            partial(worker.start_dictation, transport=httpx.MockTransport(dictation)),
        ),
        patch.object(
            worker,
            "settings",
            return_value={
                **env,
                "CHALK_ENABLE_PAID": "1",
                "SARVAM_API_KEY": S_KEY,
                "CEREBRAS_API_KEY": C_KEY,
                "PRUNA_API_KEY": P_KEY,
            },
        ),
    ):
        return worker.main()


if __name__ == "__main__":
    raise SystemExit(main())
