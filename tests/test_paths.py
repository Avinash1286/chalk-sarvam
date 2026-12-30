"""Private path planning and chapter handoff, with networking disabled by conftest."""

import json
from contextlib import asynccontextmanager
from unittest.mock import Mock

import httpx
import pytest

from chalk.control import ControlError
from chalk.gateway import create_app
from chalk.models import DEFAULT_MODEL, MODELS, chat_endpoint
from chalk.options import Generation
from chalk.path_worker import process_path
from chalk.sarvam import ENDPOINT, MODEL, read_reply, request_body
from chalk.worker import start_analysis
from tests.studio_worker import fixture, outline
from tests.test_assets import S_KEY, answer
from tests.test_gateway import AUTH, ENV, OWNER

REQUEST = {"goal": "Learn fractions by sharing", "level": "beginner", "language": "en-IN"}
CLAIM = {**REQUEST, "id": "one", "lease": "lease"}
HEADERS = {**AUTH, "Idempotency-Key": "request-1"}
OPTIONS = {"seconds": 30, "pace": "normal", "language": "en-IN", "quality": "high"}
ROUTE = "/v1/paths/one/chapters/0/generate"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@asynccontextmanager
async def studio(env, service):
    app = create_app(env, control=service)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://local"
        ) as client,
    ):
        yield client


@pytest.mark.anyio
async def test_path_worker_hands_off_one_explicit_chapter_to_the_existing_planner():
    seen = []

    def education(request):
        assert str(request.url) == ENDPOINT
        body = json.loads(request.content)
        seen.append(body["model"])
        assert body["response_format"]["json_schema"]["strict"]
        assert "max_tokens" not in body
        goal = json.loads(body["messages"][1]["content"])
        assert goal["goal"] == REQUEST["goal"] and goal["level"] == "beginner"
        return outline(request)

    control = Mock()
    process_path(control, CLAIM, S_KEY, transport=httpx.MockTransport(education))
    assert seen == [MODEL]
    assert control.call.call_count == 1
    (operation,) = control.call.call_args.args
    completed = control.call.call_args.kwargs
    assert operation == "finishPath"
    assert completed["receipt"]["status"] == "complete"
    assert completed["receipt"]["total_tokens"] == 95
    assert completed["id"] == "one" and completed["lease"] == "lease"
    # Convex rejects extra local transport/parser fields even on a successful turn.
    assert set(completed["receipt"]) <= {
        "status",
        "request_sha256",
        "response_sha256",
        "elapsed_ms",
        "http_status",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
    }
    assert S_KEY not in json.dumps(completed)
    row = {**REQUEST, "status": "ready", **completed["result"]}
    assert len(row["chapters"]) == 3

    def call(operation, **body):
        assert body.pop("owner") == OWNER
        if operation == "path":
            assert body == {"id": "one"}
            return row
        assert operation == "create"
        assert body["chapter"] == {"id": "one", "index": 0} and body["key"] == "request-1"
        assert body["kind"] == "generate" and body["details"]["language"] == "en-IN"
        return {"id": "lesson"}

    control.call.side_effect = call
    async with studio({**ENV, "CHALK_ENABLE_PAID": "1"}, control) as app:
        response = await app.post(ROUTE, json=OPTIONS, headers=HEADERS)
        assert response.status_code == 202 and response.json() == {"id": "lesson"}
        control.upload.assert_called_once()
        raw, mime = control.upload.call_args.args
        assert mime == "application/json"
        generation = Generation.model_validate_json(raw)
        assert generation.topic.startswith(row["chapters"][0]["title"])
        assert row["chapters"][0]["objective"] in generation.topic
        assert row["chapters"][1]["title"] in generation.topic
        assert REQUEST["goal"] not in generation.topic
        request = generation.planner_request()
        assert request.model == DEFAULT_MODEL
        with httpx.Client(transport=httpx.MockTransport(fixture)) as client:
            data = client.post(chat_endpoint(request.model), json=request_body(request))
            plan, _ = read_reply(data.content, request, streaming=True)
            assert plan.title == "What is one quarter" and len(plan.scenes) == 2


@pytest.mark.parametrize("mode", ["timeout", "duplicate", "invalid", "rejected"])
def test_no_blind_retry_after_invalid_response_or_ambiguous_charge(mode):
    calls = []

    def provider(request):
        calls.append(json.loads(request.content))
        if mode == "timeout":
            raise httpx.ReadTimeout("private error")
        if mode == "rejected":
            return httpx.Response(429)
        if mode == "duplicate":
            chapter = {"title": "Number", "objective": "Compare numbers."}
            return answer({"title": "Maths", "chapters": [chapter] * 3})
        return answer({"title": "Maths", "chapters": []})

    service = Mock()
    service.call.side_effect = ControlError(409)
    process_path(
        service, {**CLAIM, "language": "hi-IN"}, S_KEY, transport=httpx.MockTransport(provider)
    )
    assert len(calls) == 1
    assert "Devanagari" in calls[0]["messages"][1]["content"]
    assert service.call.call_count == 1
    result = service.call.call_args.kwargs
    assert "result" not in result
    status = {"timeout": "unknown", "rejected": "rejected"}.get(mode, "complete")
    assert result["receipt"]["status"] == status
    assert "failure" not in result["receipt"]
    assert "allow_complete_length" not in result["receipt"]


@pytest.mark.anyio
async def test_no_generation_for_guests_or_when_paid_work_is_off():
    service = Mock()
    async with studio(ENV, service) as app:
        assert (await app.get("/v1/paths")).status_code == 401
        assert (await app.delete("/v1/paths/one")).status_code == 401
        assert (await app.post("/v1/paths", json=REQUEST, headers=HEADERS)).status_code == 403
        assert (await app.post(ROUTE, json=OPTIONS, headers=HEADERS)).status_code == 403
        start_analysis(service, ENV, "claimPath", process_path)()
        service.call.assert_not_called()
        service.upload.assert_not_called()


@pytest.mark.anyio
async def test_owner_scope_and_validation_before_any_video_upload():
    service = Mock()
    env = {**ENV, "CHALK_ENABLE_PAID": "1"}
    async with studio(env, service) as app:
        assert (await app.post("/v1/paths", json=REQUEST, headers=AUTH)).status_code == 422
        for change in [{"goal": " "}, {"level": "reader"}, {"language": "fr"}, {"owner": "bob"}]:
            response = await app.post("/v1/paths", json={**REQUEST, **change}, headers=HEADERS)
            assert response.status_code == 422
        assert (
            await app.post(ROUTE, json={**OPTIONS, "topic": "unrelated"}, headers=HEADERS)
        ).status_code == 422
        service.call.assert_not_called()
        service.call.return_value = {"id": "one"}
        assert (await app.post("/v1/paths", json=REQUEST, headers=HEADERS)).json() == {"id": "one"}
        service.call.assert_called_once_with("createPath", owner=OWNER, key="request-1", **REQUEST)
        service.call.return_value = {"status": "running"}
        assert (await app.post(ROUTE, json=OPTIONS, headers=HEADERS)).status_code == 409
        service.call.return_value = {"status": "ready", "language": "hi-IN", "chapters": [{}]}
        assert (await app.post(ROUTE, json=OPTIONS, headers=HEADERS)).status_code == 422
        assert (
            await app.post(ROUTE.replace("/0/", "/-1/"), json=OPTIONS, headers=HEADERS)
        ).status_code == 404
        service.call.side_effect = ControlError(404)
        assert (await app.post(ROUTE, json=OPTIONS, headers=HEADERS)).status_code == 404
        service.upload.assert_not_called()
        service.call.side_effect = None
        await app.get("/v1/paths?cursor=next", headers=AUTH)
        service.call.assert_called_with("paths", owner=OWNER, cursor="next")
        await app.put("/v1/paths/one/chapters/2", json={"completed": True}, headers=AUTH)
        service.call.assert_called_with(
            "saveProgress", owner=OWNER, id="one", index=2, completed=True
        )
        assert (await app.delete("/v1/paths/one", headers=AUTH)).status_code == 204
        service.call.assert_called_with("deletePath", owner=OWNER, id="one")


@pytest.mark.anyio
async def test_question_handoff_never_accepts_a_claim_of_correctness():
    service = Mock()
    service.call.return_value = {"id": "one"}
    url = "/v1/paths/one/chapters/0/check"
    async with studio(ENV, service) as app:
        data = {"kind": "diagnostic", "choice": -1}
        for invalid in [{"choice": True}, {"choice": 3}, {"correct": True}, {"kind": "grade"}]:
            assert (await app.put(url, json={**data, **invalid}, headers=AUTH)).status_code == 422
        assert (await app.put(url, json=data, headers=AUTH)).status_code == 200
        service.call.assert_called_once_with("answerCheck", owner=OWNER, id="one", index=0, **data)


def test_challenge_or_reteach_without_passing_assessment_history():
    from chalk.paths import ChapterSettings, chapter_brief

    chapter = {"title": "Share squares", "objective": "Compare pieces of a whole."}
    path = {**REQUEST, "status": "ready", "title": "Fractions", "chapters": [chapter]}
    settings = ChapterSettings(**OPTIONS)
    chapter["diagnostic"] = {"correct": False, "choice": -1, "question": "private prediction"}
    brief = chapter_brief(path, 0, settings).topic
    assert "first principles" in brief and "private prediction" not in brief
    chapter["practice"] = {"correct": True}
    assert "Challenge the learner" in chapter_brief(path, 0, settings).topic


def test_unusable_optional_pairs_do_not_hide_the_other_chapters():
    from chalk.path_worker import prepare_curriculum
    from tests.studio_worker import _checks

    chapters = [
        dict(title=f"Skill {i}", objective="Use paper to compare shares.", **_checks(i))
        for i in range(3)
    ]
    chapters[0]["diagnostic"].update(correct_answer_text="A", wrong_answer_texts=["B", "C"])
    chapters[1]["practice"]["scenario"] = "A 电池 in a circuit."
    q = chapters[2]["practice"]
    q["wrong_answer_texts"][0] = q["correct_answer_text"].upper()
    result = prepare_curriculum(dict(title="Fractions", chapters=chapters))["chapters"]
    assert len(result) == 3
    for item in result[:2]:
        assert "diagnostic" not in item and "practice" not in item
    check = result[2]["practice"]
    assert len(check["choices"]) == 2
    assert check["choices"][check["answer"]] == q["correct_answer_text"]


@pytest.mark.anyio
async def test_chapter_model_is_bound_to_the_private_explainer():
    service = Mock()
    path = {
        **REQUEST,
        "status": "ready",
        "title": "Fractions",
        "chapters": [{"title": "Halves", "objective": "Share a pie equally."}],
    }
    service.call.side_effect = [path, {"id": "lesson"}]
    chosen = next(m for m in MODELS if m != MODEL)
    async with studio({**ENV, "CHALK_ENABLE_PAID": "1"}, service) as app:
        response = await app.post(ROUTE, json={**OPTIONS, "model": "unknown"}, headers=HEADERS)
        assert response.status_code == 422
        service.call.assert_not_called()
        response = await app.post(ROUTE, json={**OPTIONS, "model": chosen}, headers=HEADERS)
        assert response.status_code == 202
    source = Generation.model_validate_json(service.upload.call_args.args[0])
    assert (
        source.planner_request().model
        == chosen
        == service.call.call_args.kwargs["details"]["model"]
    )
