import json
import sys

import httpx
import pytest

from chalk.run import RunError
from showcase import translate
from showcase.gallery import source_digest

KEY = "synthetic-translation-key"
LESSON = {"slug": "sun", "language": "English", "captions_ms": [[0, 1000, "Light"]]}
QUESTION = {
    "question": "Which source?",
    "choices": ["Sun", "Moon", "Earth"],
    "answer": 0,
    "explanation": "The Sun emits light.",
    "startMs": 0,
    "endMs": 1000,
}


def test_cli_defaults_to_counting_without_credentials(tmp_path, monkeypatch, capsys):
    here = tmp_path / "showcase"
    here.mkdir()
    (here / "lessons.json").write_text(json.dumps([LESSON]), encoding="utf-8")
    (here / "practice.json").write_text(json.dumps({"sun": [QUESTION]}), encoding="utf-8")
    monkeypatch.setattr(translate, "HERE", here)
    monkeypatch.setattr(sys, "argv", ["showcase.translate"])
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.setattr(translate, "dotenv_values", lambda *a, **kw: pytest.fail("read .env"))
    translate.main()
    total = len("LightWhich source?SunMoonEarthThe Sun emits light.")
    assert f"6 fields, {total} input characters" in capsys.readouterr().out
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize(
    ("text", "limit", "error"),
    [("Light", 5, "budget"), ("  ", 100, "short caption"), ("a" * 2001, 3000, "short caption")],
)
def test_preflight_validates_entire_batch_before_spending(tmp_path, text, limit, error):
    other = {**LESSON, "slug": "other", "captions_ms": [[0, 100, text]]}
    with (
        httpx.Client(transport=httpx.MockTransport(lambda req: pytest.fail("sent"))) as client,
        pytest.raises(RunError, match=error),
    ):
        translate.prepare(
            [LESSON, other], {"sun": [], "other": []}, tmp_path, limit=limit, key=KEY, client=client
        )
    assert not list(tmp_path.iterdir())


def test_draft_preserves_choice_order_and_binds_grading_and_timing_to_original():
    tamil = {"slug": "sky", "language": "Tamil", "captions_ms": [[25, 500, "வானம்"]]}
    calls = []

    def record(body):
        calls.append(body)
        return f"line {len(calls)}"

    result = translate.draft([LESSON, tamil], {"sun": [QUESTION], "sky": []}, record)
    assert result["sun"] == {
        "language": "Hindi",
        "sourceSha256": source_digest(LESSON, [QUESTION]),
        "captions": ["line 1"],
        "practice": [
            {
                "question": "line 2",
                "choices": ["line 3", "line 4", "line 5"],
                "explanation": "line 6",
            }
        ],
    }
    assert [call["input"] for call in calls[:6]] == [
        "Light",
        "Which source?",
        "Sun",
        "Moon",
        "Earth",
        "The Sun emits light.",
    ]
    assert result["sky"]["language"] == "English"
    assert calls[-1]["source_language_code"] == "ta-IN"
    assert calls[-1]["target_language_code"] == "en-IN"


def test_cached_draft_skips_repeated_cues_and_resumes_without_spending(tmp_path, capsys):
    calls = []

    def reply(request):
        calls.append(request)
        assert request.method == "POST"
        assert str(request.url) == "https://api.sarvam.ai/translate"
        assert request.headers["api-subscription-key"] == KEY
        assert json.loads(request.content) == {
            "input": "Light",
            "source_language_code": "en-IN",
            "target_language_code": "hi-IN",
            "mode": "formal",
            "model": "sarvam-translate:v1",
        }
        return httpx.Response(200, json={"translated_text": " प्रकाश "})

    repeated = {**LESSON, "captions_ms": [[0, 500, "Light"], [500, 1000, "Light"]]}
    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        for _ in range(2):
            translate.prepare([repeated], {"sun": []}, tmp_path, limit=10, key=KEY, client=client)
            data = json.loads((tmp_path / "draft.json").read_bytes())
            assert data["sun"]["captions"] == ["प्रकाश", "प्रकाश"]
    assert len(calls) == 1
    assert KEY not in capsys.readouterr().out
    assert all(KEY.encode() not in f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (None, "transport failed"),
        (b"not JSON", "Invalid translation"),
        (b"{}", "Invalid translation"),
        (b'{"translated_text": " "}', "Empty translation"),
        (b'{"translated_text": 1}', "Empty translation"),
    ],
)
def test_unusable_results_never_publish_or_repeat(tmp_path, response, error):
    calls = []

    def reply(request):
        calls.append(request)
        if response is None:
            raise httpx.ReadTimeout("uncertain")
        return httpx.Response(200, content=response)

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        for expected in (error, "Unsettled" if response is None else error):
            with pytest.raises(RunError, match=expected):
                translate.prepare([LESSON], {"sun": []}, tmp_path, limit=5, key=KEY, client=client)
    assert len(calls) == 1
    assert not (tmp_path / "draft.json").exists()
    receipt = json.loads(next(tmp_path.glob("*/receipt.json")).read_bytes())
    assert receipt["status"] == ("unknown" if response is None else "complete")
