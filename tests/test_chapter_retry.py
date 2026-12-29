"""Private chapter retries must bind to verified receipts, never browser claims."""

import json
from unittest.mock import Mock

import httpx
import pytest

from chalk.lesson import LessonRequest
from chalk.models import DEFAULT_MODEL
from chalk.planning import normalize_plan
from chalk.run import PlanRejected, rejected_plan_on_disk, submit
from tests.plan_stream import plan_response
from tests.test_gateway import AUTH, ENV, OWNER
from tests.test_paths import HEADERS, studio

JOB = "r" * 32
CHAPTER = "/v1/paths/course/chapters/0/retry"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def rejected(tmp_path, monkeypatch, orbit):
    monkeypatch.chdir(tmp_path)
    req = LessonRequest(topic="Where does the light go?", model=DEFAULT_MODEL, seconds=60)
    run_id = "generated-" + JOB
    root = tmp_path / "runs"
    seen = []

    def invalid(http_request):
        seen.append(http_request)
        orbit["scenes"][2]["micro_idea"] = " "
        return plan_response(orbit)

    with httpx.Client(transport=httpx.MockTransport(invalid)) as client:
        with pytest.raises(PlanRejected):
            submit(req, key="", cerebras_key="private-key", root=root, run_id=run_id, client=client)
    assert len(seen) == 2
    return req, root / run_id


def test_legacy_proof_requires_both_operations_and_no_assets(rejected):
    req, folder = rejected
    assert rejected_plan_on_disk(JOB, req)
    assert not rejected_plan_on_disk("../" + JOB, req)
    assert not rejected_plan_on_disk(JOB, req.model_copy(update={"seconds": 30}))
    receipt = folder / "plan-correction" / "receipt.json"
    result = json.loads(receipt.read_bytes())
    assert "micro_idea" in result["validation_detail"]
    assert "response_sha256" in result
    receipt.write_text(json.dumps({**result, "status": "unknown"}))
    assert not rejected_plan_on_disk(JOB, req)
    # Legacy planners sometimes closed a 200 SSE stream during schema checks.
    receipt.write_text(json.dumps({**result, "incomplete": True}))
    assert rejected_plan_on_disk(JOB, req)
    (folder / "assets").mkdir()
    assert not rejected_plan_on_disk(JOB, req)


@pytest.mark.anyio
async def test_legacy_retry_uses_authenticated_job_identity_only(rejected):
    req, _ = rejected
    control = Mock()
    old = {"id": JOB, "details": req.model_dump(), "status": "failed", "error": "generation_failed"}
    row = {"chapters": [{"jobId": JOB, "jobStatus": "failed", "jobError": old["error"]}]}
    calls = {"path": row, "status": old, "retryChapter": {"id": "next", "status": "queued"}}
    control.call.side_effect = lambda op, **kwargs: calls[op]
    async with studio({**ENV, "CHALK_ENABLE_PAID": "1"}, control) as client:
        path = await client.get("/v1/paths/course", headers=AUTH)
        assert path.json()["chapters"][0]["canRetry"] is True
        for extra in ({"verifiedPlanInvalid": True}, {"model": DEFAULT_MODEL}, {"owner": "bob"}):
            response = await client.post(CHAPTER, headers=HEADERS, json={"jobId": JOB, **extra})
            assert response.status_code == 422
        result = await client.post(CHAPTER, headers=HEADERS, json={"jobId": JOB})
        assert result.status_code == 202 and result.json()["id"] == "next"
        control.call.assert_called_with(
            "retryChapter",
            id=JOB,
            owner=OWNER,
            key="request-1",
            chapter={"id": "course", "index": 0},
            verifiedPlanInvalid=True,
        )
        for condition in ("leaseExpired", "assetsReady"):
            calls["status"] = {**old, condition: True}
            path = await client.get("/v1/paths/course", headers=AUTH)
            assert not path.json()["chapters"][0]["canRetry"]
    control.upload.assert_not_called()


@pytest.mark.anyio
async def test_retry_respects_private_access_and_paid_switch():
    control = Mock()
    async with studio(ENV, control) as client:
        assert (await client.post(CHAPTER, json={"jobId": JOB})).status_code == 401
        assert (await client.post(CHAPTER, headers=HEADERS, json={"jobId": JOB})).status_code == 403
    control.call.assert_not_called()


def test_display_and_word_repairs_preserve_creative_content(orbit):
    req = LessonRequest(topic="Why do satellites stay in orbit?", seconds=60)
    orbit["title"] = "Why do satellites stay up? " + "Extra context. " * 14
    orbit["scenes"][1].update(title="पानी " * 32, target_words=0)
    orbit["scenes"][2].update(micro_idea="abcde" * 165)
    plan = normalize_plan(orbit, req)
    assert plan.title == "Why do satellites stay up?"
    assert plan.scenes[1].title.endswith("पानी…")
    assert plan.scenes[2].micro_idea == orbit["scenes"][2]["micro_idea"]
    assert sum(scene.target_words for scene in plan.scenes) == req.target_words
    assert orbit["scenes"][1]["target_words"] == 0


def test_repeated_tail_is_repaired_only_in_new_drafts(orbit):
    req = LessonRequest(topic="Why do satellites stay in orbit?", seconds=60)
    base = "The pull of gravity bends the path"
    draft = base + " toward Earth" * 120 + " toward]"
    orbit["scenes"][1]["micro_idea"] = draft
    orbit["scenes"][1]["spoken_steps"] = [base + " inward" * 60 + "."]
    orbit["visual_conventions"] = [f"Arrow {i} points right" for i in range(16)]
    plan = normalize_plan(orbit, req)
    assert plan.scenes[1].micro_idea == base + " toward Earth"
    assert plan.scenes[1].spoken_steps == [base + " inward."]
    assert plan.visual_conventions == orbit["visual_conventions"]
    assert normalize_plan(orbit, req, plan_version=1).scenes[1].micro_idea == draft
    assert orbit["scenes"][1]["micro_idea"] == draft


def test_distinct_details_and_deliberate_repetitions_survive(orbit):
    req = LessonRequest(topic="Why do satellites stay in orbit?", seconds=60)
    details = [
        "Follow this pattern " + "0 1 " * 30,
        " ".join(f"At marker {i} watch the path" for i in range(100)),
        "A beat repeats again and again and again.",
    ]
    orbit["scenes"][2]["spoken_steps"] = details
    plan = normalize_plan(orbit, req)
    assert plan.scenes[2].spoken_steps == [line.strip() for line in details]


def test_long_speech_inventory_keeps_every_clause(orbit):
    req = LessonRequest(topic="Why do satellites stay in orbit?", seconds=60)
    lines = [f"Position {index}." for index in range(17)]
    orbit["scenes"][0]["spoken_steps"] = lines
    plan = normalize_plan(orbit, req)
    assert len(plan.scenes[0].spoken_steps) == 8
    assert " ".join(plan.scenes[0].spoken_steps) == " ".join(lines)
    assert orbit["scenes"][0]["spoken_steps"] == lines
