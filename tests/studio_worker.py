"""Offline provider worker for the Studio Chrome test, on a dedicated local queue.

Run python -m tests.studio_worker instead of the paid worker. Only the two
30-second questions in LESSONS are supported. The media contains a quiet
test pulse, not speech. The encoder, Convex and browser use their real paths.
"""

import base64
import io
import json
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
from chalk.paid import STT, TTS
from chalk.sarvam import ENDPOINT
from tests.test_assets import P_KEY, S_KEY, answer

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
    "How do I find the area of a rectangle?": {
        "Three squares across": [
            "We can measure the space inside a rectangle by counting the unit squares that fit.",
            "Across the top of this rectangle we have space for exactly three squares in a row.",
        ],
        "Two equal rows": [
            "A second row of three squares fits directly under the first, filling the rectangle.",
            "Multiply the three squares across by the two rows down to get six square units of area.",
        ],
    },
}
# Each board has its own heading, dimensions and count of colored cells.
GRIDS = {
    "Four equal parts": (2, 2, 4),
    "One quarter": (2, 2, 1),
    "Three squares across": (3, 1, 3),
    "Two equal rows": (3, 2, 6),
}
PHRASES = {title: lines for lesson in LESSONS.values() for title, lines in lesson.items()}


def board(title):
    cols, rows, colored = GRIDS[title]
    image = Image.new("RGB", pruna.SIZE, "white")
    draw = ImageDraw.Draw(image)
    draw.text((768, 60), title, anchor="mt", font=ImageFont.load_default(64), fill="black")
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
    if url == ENDPOINT:
        body = json.loads(request.content)
        content = body["messages"][1]["content"]
        match body["response_format"]["json_schema"]["name"]:
            case "lesson_plan":
                brief = json.loads(content)
                if brief["target_seconds"] == 30 and brief["topic"] in LESSONS:
                    return answer(plan(brief["topic"]))
            case "lesson_voiceover":
                lesson = next(scene for topic, scene in LESSONS.items() if topic in content)
                return answer({f"s0{i}": v for i, v in enumerate(lesson.values(), 1)})
            case "board_direction":
                scene = json.loads(content)
                return answer(
                    {
                        "teaching_point": scene["teaching_point"],
                        "composition": scene["layout_guide"],
                        "beats": {
                            "ink_1": {
                                "drawing": "One square tile",
                                "position": "left",
                                "labels": [],
                            },
                            "ink_2": {
                                "drawing": "Remaining tiles",
                                "position": "right",
                                "labels": [],
                            },
                        },
                    }
                )
    if url == TTS:
        script = json.loads(request.content)["text"]
        title = next(k for k, v in PHRASES.items() if " ".join(v) == script)
        return httpx.Response(200, json={"audios": [base64.b64encode(probe(title)).decode()]})
    if url == STT:
        title = next(k for k in PHRASES if probe(k) in request.content)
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
        title = json.loads(json.loads(request.content)["input"]["prompt"])["heading"]["text"]
        return httpx.Response(201, json={"id": title.replace(" ", "-")})
    if url.startswith(pruna.ENDPOINT + "/status/"):
        pid = url.rsplit("/", 1)[1]
        return httpx.Response(
            200, json={"status": "succeeded", "output": f"/v1/predictions/delivery/{pid}.png"}
        )
    if url.startswith(pruna.ENDPOINT + "/delivery/"):
        title = url.rsplit("/", 1)[1].removesuffix(".png").replace("-", " ")
        return httpx.Response(200, content=board(title), headers={"Content-Type": "image/png"})
    raise AssertionError("Unsupported offline fixture request")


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
            "settings",
            return_value={
                **env,
                "CHALK_ENABLE_PAID": "1",
                "SARVAM_API_KEY": S_KEY,
                "PRUNA_API_KEY": P_KEY,
            },
        ),
    ):
        return worker.main()


if __name__ == "__main__":
    raise SystemExit(main())
