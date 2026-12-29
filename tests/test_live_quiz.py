"""Run the private quiz path against an in-process worker and simulated Sarvam."""

import json

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from chalk.live_gateway import install_live
from chalk.live_quiz import Quiz
from chalk.live_worker import worker
from chalk.models import CEREBRAS_ENDPOINT

ENV = {"CHALK_ENABLE_LIVE": "1", "CHALK_LIVE_SECRET": "s" * 48}
HEADERS = {"X-Chalk-Request": "studio-v1", "Idempotency-Key": "quiz-1"}
ROUTE = "/v1/jobs/abc/tutor/quiz"
PAUSE = {"atMs": 2000}
QUIZ = {
    "title": "दिशा",
    "questions": [
        {
            "question": "तीर की नोक किस दिशा में है?",
            "choices": ["बाएँ", "दाएँ", "ऊपर", "नीचे"],
            "answer": "दाएँ",
            "reason": "तीर की नोक दाएँ है।",
        },
        {
            "question": "तीर की नोक क्या दिखाती है?",
            "choices": ["दिशा", "रंग", "समय", "तापमान"],
            "answer": "दिशा",
            "reason": "नोक गति की दिशा दिखाती है।",
        },
        {
            "question": "तीर उलटने पर नोक किस ओर होगी?",
            "choices": ["ऊपर", "नीचे", "बाएँ", "दाएँ"],
            "answer": "बाएँ",
            "reason": "दाएँ की विपरीत दिशा बाएँ है।",
        },
    ],
}


@pytest.mark.parametrize(
    "change",
    [
        {"question": QUIZ["questions"][1]["question"]},
        {"choices": ["1", "2", "3"], "answer": "1"},
        {"choices": ["1", "2", "3", "1 "], "answer": "1"},
        {"answer": "unlisted"},
        {"answer": ""},
        {"reason": " "},
    ],
)
def test_distinct_questions_with_unambiguous_answer_keys(change):
    first, *rest = QUIZ["questions"]
    with pytest.raises(ValueError):
        Quiz.model_validate({**QUIZ, "questions": [{**first, **change}, *rest]})


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["ok", "disabled", "timeout", "invalid", "truncated"])
async def test_owner_quiz_uses_only_paused_context_and_one_admission(mode):
    calls = []
    receipts = []
    admissions = set()

    class Service:
        def call(self, operation, **args):
            if operation == "context":
                if args["id"] != "abc":
                    raise HTTPException(404)
                assert args == {"owner": "me", "id": "abc", **PAUSE}
                return {
                    "language": "hi-IN",
                    "title": "गति",
                    "heading": "दिशा",
                    "previousPhrase": "पहले",
                    "history": ["तीर देखिए।"],
                    "phrase": "दाएँ",
                    "regions": [{"label": "तीर", "box": [0, 0, 0.5, 1]}],
                    "lines": ["Full transcript must stay private."],
                }
            if operation == "admitTutor":
                assert args["owner"] == "me" and args["id"] == "abc"
                if args["digest"] in admissions:
                    raise HTTPException(409)
                admissions.add(args["digest"])
                return "receipt"
            assert operation == "finishTutor"
            receipts.append(args)

    def provider(request):
        assert str(request.url) == CEREBRAS_ENDPOINT
        assert request.headers["authorization"] == "Bearer private-ink"
        assert "api-subscription-key" not in request.headers
        body = json.loads(request.content)
        calls.append(body)
        assert body["model"] == "inkling-2-small" and not body["stream"]
        assert body["reasoning_effort"] == "high"
        assert "Hindi" in body["messages"][0]["content"]
        assert "prediction by changing just one condition" in body["messages"][0]["content"]
        assert "last spoken idea" in body["messages"][0]["content"]
        assert json.loads(body["messages"][1]["content"]) == {
            "title": "गति",
            "heading": "दिशा",
            "spoken": ["पहले", "तीर देखिए।", "दाएँ"],
            "labels": ["तीर"],
        }
        schema = body["response_format"]["json_schema"]
        assert schema["strict"] and "$ref" not in json.dumps(schema)
        questions = schema["schema"]["properties"]["questions"]
        assert "Exactly 3 items." in questions["description"]
        choices = questions["items"]["properties"]["choices"]
        assert "Exactly 4 items." in choices["description"]
        if mode == "timeout":
            raise httpx.ReadTimeout("Unconfirmed request")
        result = QUIZ if mode != "invalid" else {**QUIZ, "questions": QUIZ["questions"][:2]}
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "length" if mode == "truncated" else "stop",
                        "message": {"content": json.dumps(result)},
                    },
                ],
                "usage": {"prompt_tokens": 123, "completion_tokens": 456},
            },
        )

    app = FastAPI()
    inference = worker(
        ENV["CHALK_LIVE_SECRET"],
        "private",
        cerebras_key="private-ink",
        transport=httpx.MockTransport(provider),
    )
    install_live(
        app,
        Service(),
        {} if mode == "disabled" else ENV,
        lambda: "me",
        transport=httpx.ASGITransport(app=inference),
    )
    async with (
        inference.router.lifespan_context(inference),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as client,
    ):
        assert (await client.post(ROUTE, json=PAUSE)).status_code == 422
        for body in ({"atMs": -1}, {"atMs": True}, {"atMs": "2000"}, {**PAUSE, "cue": {}}):
            assert (await client.post(ROUTE, headers=HEADERS, json=body)).status_code == 422
        wrong_site = {**HEADERS, "Origin": "https://other.invalid"}
        assert (await client.post(ROUTE, headers=wrong_site, json=PAUSE)).status_code == 403
        if mode != "disabled":
            foreign = await client.post(ROUTE.replace("abc", "other"), headers=HEADERS, json=PAUSE)
            assert foreign.status_code == 404
        assert not admissions and not calls
        response = await client.post(ROUTE, headers=HEADERS, json=PAUSE)
        if mode == "disabled":
            assert response.status_code == 403 and not calls and not admissions
            return
        assert (await client.post(ROUTE, headers=HEADERS, json=PAUSE)).status_code == 409
        assert len(calls) == len(receipts) == 1
        if mode == "ok":
            assert response.json() == QUIZ
        else:
            assert response.status_code == 502 and "private" not in response.text
        if mode == "timeout":
            assert receipts[0] == {"receipt": "receipt", "outcome": "interrupted"}
        else:
            assert receipts[0] == {
                "receipt": "receipt",
                "outcome": "complete",
                "inputTokens": 123,
                "outputTokens": 456,
            }
