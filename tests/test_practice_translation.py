"""Language switching is an explicit, private, metered action, never a regrade."""

import json

import httpx
import pytest
from fastapi import FastAPI

from chalk import live_gateway
from chalk.live_worker import worker
from chalk.practice_translation import Translation, TranslationRequest, checked, request_body
from chalk.sarvam import ENDPOINT, MODEL

ENV = {"CHALK_ENABLE_LIVE": "1", "CHALK_LIVE_SECRET": "s" * 48}
HEADERS = {"X-Chalk-Request": "studio-v1", "Idempotency-Key": "test-translation"}
ROUTE = "/v1/jobs/abc/practice/translation"
SELECT = {"concept": "c1", "language": "hi-IN"}
SOURCE = {
    "question": "Which temperature is lowest?",
    "choices": ["−12°C", "−5°C", "5°C"],
    "explanation": "The lowest temperature is −12°C.",
}
RESULT = {
    "question": "सबसे कम तापमान कौन सा है?",
    "choices": ["−12°C", "−5°C", "5°C"],
    "explanation": "सबसे कम तापमान −12°C है।",
    "terms": [{"original": "temperature", "translated": "तापमान"}],
}


@pytest.mark.parametrize(
    "change",
    [
        {"question": "Which temperature is lowest?", "explanation": SOURCE["explanation"]},
        {"choices": ["12°C", "−5°C", "5°C"]},
        {"choices": ["−5°C", "−12°C", "5°C"]},
        {"choices": ["−12°C", "−5°C", "5°F"]},
        {"choices": ["−12°C", "−5°C"]},
        {"explanation": "सबसे कम तापमान 12°C है।"},
    ],
)
def test_translation_keeps_every_sign_unit_and_position(change):
    task = TranslationRequest(language="hi-IN", source=SOURCE)
    with pytest.raises(ValueError):
        checked(task, Translation(**{**RESULT, **change}))


def test_flashcards_preserve_powers_and_only_quote_actual_terms():
    task = TranslationRequest(
        language="gu-IN",
        source={"question": "Area", "choices": [], "explanation": "The area is 10 cm²."},
    )
    body = request_body(task)
    assert body["reasoning_effort"] == "high"
    assert "1 m" in body["messages"][0]["content"]
    schema = body["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["choices"]["maxItems"] == 0
    result = Translation(
        question="ક્ષેત્રફળ",
        choices=[],
        explanation="ક્ષેત્રફળ ૧૦ cm² છે.",
        terms=[
            {"original": "Area", "translated": "ક્ષેત્રફળ"},
            {"original": "Width", "translated": "પહોળાઈ"},
        ],
    )
    assert [pair.original for pair in checked(task, result).terms] == ["Area"]
    result.explanation = result.explanation.replace("cm²", "m²")
    with pytest.raises(ValueError):
        checked(task, result)
    result.explanation = result.explanation.replace("m²", "cm")
    with pytest.raises(ValueError):
        checked(task, result)


@pytest.mark.parametrize(
    "language,term,definition",
    [
        ("gu-IN", "તાપમાન", "તાપમાન ઘટ્યું."),
        ("kn-IN", "ತಾಪಮಾನ", "ತಾಪಮಾನ ಕಡಿಮೆಯಾಯಿತು."),
        ("ml-IN", "താപനില", "താപനില കുറഞ്ഞു."),
        ("pa-IN", "ਤਾਪਮਾਨ", "ਤਾਪਮਾਨ ਘਟਿਆ।"),
        ("od-IN", "ତାପମାତ୍ରା", "ତାପମାତ୍ରା କମିଲା।"),
    ],
)
def test_terms_stay_in_the_two_scripts_on_a_private_review_card(language, term, definition):
    source = {"question": "Temperature", "choices": [], "explanation": "Temperature fell."}
    task = TranslationRequest(language=language, source=source)
    result = Translation(
        question=term,
        choices=[],
        explanation=definition,
        terms=[{"original": "Temperature", "translated": term}],
    )
    assert checked(task, result).terms[0].translated == term


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["ok", "rejected", "timeout", "disabled"])
async def test_private_language_switch_charges_only_one_explicit_action(monkeypatch, mode):
    calls = []
    events = []

    class Service:
        def call(self, name, **kwargs):
            events.append((name, kwargs))
            if name == "admitTutor":
                assert kwargs["owner"] == "me" and kwargs["id"] == "abc"
                return "receipt"
            assert name == "finishTutor" and kwargs["receipt"] == "receipt"

    def practice(service, owner, job):
        assert owner == "me" and job == "abc"
        return {"items": [{**SOURCE, "id": "c1", "answer": 0, "page": 2, "scene": 1}]}

    def provider(req):
        assert str(req.url) == ENDPOINT and req.headers["api-subscription-key"] == "private"
        body = json.loads(req.content)
        calls.append(body)
        assert body["model"] == MODEL
        assert "Hindi" in body["messages"][0]["content"]
        data, target = body["messages"][1]["content"].split("\n")
        assert json.loads(data) == [SOURCE["question"], SOURCE["choices"], SOURCE["explanation"]]
        assert "हिन्दी" in target
        if mode == "timeout":
            raise httpx.ReadTimeout("No response")
        result = RESULT if mode == "ok" else {**RESULT, "choices": []}
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(result)}}],
                "usage": {"prompt_tokens": 400, "completion_tokens": 100},
            },
        )

    monkeypatch.setattr(live_gateway, "practice", practice)
    app = FastAPI()
    inference = worker(
        ENV["CHALK_LIVE_SECRET"],
        "private",
        cerebras_key="private-ink",
        transport=httpx.MockTransport(provider),
    )
    live_gateway.install_live(
        app,
        Service(),
        ENV if mode != "disabled" else {},
        lambda: "me",
        transport=httpx.ASGITransport(app=inference),
    )
    async with (
        inference.router.lifespan_context(inference),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as client,
    ):
        assert (await client.post(ROUTE, json=SELECT)).status_code == 422
        for bad in ({"language": "or-IN"}, {"prompt": "arbitrary text"}):
            res = await client.post(ROUTE, headers=HEADERS, json={**SELECT, **bad})
            assert res.status_code == 422
        if mode != "disabled":
            res = await client.post(ROUTE, headers=HEADERS, json={**SELECT, "concept": "c2"})
            assert res.status_code == 404
        assert not calls and not events
        res = await client.post(ROUTE, headers=HEADERS, json=SELECT)
        if mode == "disabled":
            assert res.status_code == 403 and not calls and not events
            return
        assert len(calls) == 1
        assert [name for name, _ in events] == ["admitTutor", "finishTutor"]
        if mode == "ok":
            assert res.json() == RESULT
        else:
            assert res.status_code == 502 and "temperature" not in res.text
        usage = events[-1][1]
        if mode == "timeout":
            assert usage["outcome"] == "interrupted"
        else:
            assert usage["inputTokens"] == 400 and usage["outputTokens"] == 100
