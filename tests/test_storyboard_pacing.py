"""The one existing correction can edit speech without replacing approved artwork."""

import json

import httpx
import pytest

from chalk.lesson import LessonRequest
from chalk.models import apply_model
from chalk.paid import exchange
from chalk.planning import director_inputs, normalize_plan
from chalk.run import RunError
from chalk.sarvam import ENDPOINT
from chalk.storyboard import director, prompts
from chalk.storyboard.core import PlanError
from tests.storyboard_fixtures import direction

KEY = "offline-pacing"
DRAFT = (
    "Drop a stone from a ledge.",
    "Gravity pulls it toward Earth. Why does a satellite stay up?",
)
EDIT = (
    "Drop a stone from a ledge and watch it fall. The ledge no longer supports the stone.",
    "Gravity pulls it toward Earth. That same pull still acts far above the planet. Why does a satellite stay up?",
)
GRAPHICS = [
    ("A stone at the edge of a cliff.", "#F95238", (180, 320, 230, 175)),
    ("A stone falling straight toward the ground.", "#F95238", (625, 260, 180, 290)),
]


@pytest.fixture
def job(orbit):
    request = LessonRequest(topic="Why do satellites orbit?", seconds=60)
    plan = normalize_plan(orbit, request)
    return {**director_inputs(plan, request)[0], "model": "qwen38-27b"}


def _exchange(calls, *replies):
    def respond(request):
        assert str(request.url) == ENDPOINT
        body = json.loads(request.content)
        reply = replies[len(calls)]
        calls.append(body)
        if isinstance(reply, httpx.Response):
            return reply
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(reply)}, "finish_reason": "stop"}],
                "usage": {"total_tokens": 75},
            },
        )

    return httpx.Client(transport=httpx.MockTransport(respond))


def _run(root, job, reply):
    draft = direction(job["scene_plan"], DRAFT, GRAPHICS, caption="EARTH")
    draft["scene"]["claims_risk"] = "high"
    with _exchange(calls := [], draft, reply) as client:
        approved = director.direct(client, KEY, job, root)
        assert director.direct(client, KEY, job, root) == approved
        assert director.complete_design(client, KEY, job, root, approved) == approved
    assert len(calls) == 2
    assert [body["response_format"]["json_schema"]["name"] for body in calls] == [
        "SceneDirection",
        "PacingEdit",
    ]
    assert approved["scene"]["claims_risk"] == "high"
    assert approved["design"]["master_prompt"] == draft["design"]["master_prompt"]
    assert [b["phrase"] for b in approved["scene"]["beats"]] == [
        b["phrase"] for b in draft["scene"]["beats"]
    ]
    return approved["scene"]["narration"], calls


def test_pacing_turn_preserves_author_cues_art_and_review(job, tmp_path):
    text, (full, patch) = _run(tmp_path, job, {"narration": " ".join(EDIT)})
    assert text == " ".join(EDIT)
    assert full["model"] == patch["model"] == "qwen38-27b"
    assert patch["response_format"]["json_schema"]["schema"]["required"] == ["narration"]
    envelope = json.loads(patch["messages"][1]["content"])
    assert envelope["task"]["pacing_revision"]["spoken_draft"] == " ".join(DRAFT)
    assert envelope["task"]["cues"][1]["labels"] == ["EARTH"]
    assert "static_worked_example" not in envelope
    assert "visual_topology" not in json.dumps(patch)
    assert len(json.dumps(patch)) < len(json.dumps(full))
    assert (tmp_path / "direction-correction/usage.json").is_file()
    assert not (tmp_path / "design").exists()


@pytest.mark.parametrize(
    "reply",
    [
        {"narration": " ".join(EDIT), "design": {"texts": []}},
        {
            "narration": " ".join(EDIT).replace(
                "Gravity pulls it toward", "The planet attracts it toward"
            )
        },
        {"narration": " ".join(EDIT).replace("toward Earth", "toward the planet")},
        {"narration": " ".join(EDIT).replace("Why does a satellite stay up?", "Can you see it?")},
        {"narration": " ".join(EDIT[::-1])},
        {"narration": " ".join(EDIT).replace("The ledge", "Drop a stone from a ledge. The ledge")},
        {"narration": " ".join(DRAFT).replace("from a ledge", "from here")},
        {
            "narration": " ".join(EDIT).replace(
                "Drop a stone", "We can start with one simple question now. Drop a stone"
            )
        },
    ],
)
def test_bad_edit_keeps_exact_original_without_buying_another_turn(reply, job, tmp_path):
    text, _ = _run(tmp_path, job, reply)
    assert text == " ".join(DRAFT)


def test_narration_length_cannot_hide_a_bad_board(job, tmp_path):
    draft = direction(
        job["scene_plan"],
        DRAFT,
        GRAPHICS,
        caption="A long sentence that would not be legible on a single line",
    )
    fixed = direction(job["scene_plan"], EDIT, GRAPHICS)
    with _exchange(calls := [], draft, fixed) as client:
        approved = director.direct(client, KEY, job, tmp_path)
    assert approved["scene"]["narration"] == " ".join(EDIT)
    assert [body["response_format"]["json_schema"]["name"] for body in calls] == [
        "SceneDirection",
        "SceneDirection",
    ]


def test_uncertain_pacing_receipt_never_reissues_or_hides_failure(job, tmp_path):
    draft = direction(job["scene_plan"], DRAFT, GRAPHICS)
    with _exchange(calls := [], draft, httpx.Response(503)) as client:
        with pytest.raises(RunError, match="HTTP 503"):
            director.direct(client, KEY, job, tmp_path)
        with pytest.raises(RunError, match="Unsettled"):
            director.direct(client, KEY, job, tmp_path)
    assert len(calls) == 2
    assert not (tmp_path / "direction.json").exists()


@pytest.mark.parametrize("title", ["The falling stone", "Speed in km/h"])
def test_precompact_full_correction_still_replays_with_exact_selected_model(job, tmp_path, title):
    job["scene_plan"]["title"] = title
    draft = direction(job["scene_plan"], DRAFT, GRAPHICS)
    fixed = direction(job["scene_plan"], EDIT, GRAPHICS)
    turn = director._Turn(job, "high")
    with _exchange(calls := [], draft, fixed) as client:

        def classic(path, *, correction=False):
            stage, task = turn.prepare(recorded=tmp_path / "direction/request.json")
            assert stage == "SceneDirection"
            body = apply_model(
                prompts.sarvam_body(stage, task, classic=True, correction=correction), job["model"]
            )
            raw = exchange(path, client=client, key=KEY, url=ENDPOINT, body=body)
            return turn._answer(raw, False, path, stage, task), task

        submitted, payload = classic(tmp_path / "direction")
        with pytest.raises(PlanError, match="narration has") as invalid:
            turn.validate("SceneDirection", submitted, payload)
        turn.feedback, turn.previous, turn.corrected = str(invalid.value), submitted, True
        classic(tmp_path / "direction-correction", correction=True)
        approved = director.direct(client, KEY, job, tmp_path)
        assert approved["scene"]["narration"] == " ".join(EDIT)
        assert approved["scene"]["title"] == title.upper()
        assert approved["design"]["texts"][0]["text"] == title.upper()
        assert approved["design"]["master_prompt"] == fixed["design"]["master_prompt"]
        body = tmp_path / "direction-correction/request.json"
        body.write_bytes(body.read_bytes() + b" ")
        with pytest.raises(RunError, match="Direction request changed"):
            director.direct(client, KEY, job, tmp_path)
        with pytest.raises(RunError, match="Direction request changed"):
            director.direct(client, KEY, dict(job, model="gemma4"), tmp_path)
    assert len(calls) == 2


def test_precompact_cue_replay_keeps_original_case_in_submitted_patch(job, tmp_path):
    title = "The falling stone"
    job["scene_plan"]["title"] = title
    draft = direction(job["scene_plan"], EDIT, GRAPHICS)
    patch = {
        "narration": draft["scene"]["narration"],
        "phrases": [b["phrase"] for b in draft["scene"]["beats"]],
    }
    draft["scene"]["beats"][0]["phrase"] = "A missing cue"
    turn = director._Turn(job, "high")
    stage, task = turn.prepare()
    first = tmp_path / "direction"
    old_body = prompts.sarvam_body(stage, task, classic=True)
    with _exchange(calls := [], draft, patch) as client:
        raw = exchange(
            first, client=client, key=KEY, url=ENDPOINT, body=apply_model(old_body, job["model"])
        )
        turn.previous = turn._answer(raw, False, first, stage, task)
        turn.classic = turn.corrected = True
        with pytest.raises(PlanError, match="Teaching phrases") as exc:
            turn.validate(stage, turn.previous, task)
        turn.feedback = str(exc.value)
        stage, task = turn.prepare()
        assert stage == "OpeningCue"
        assert task["original_script"]["title"] == title
        patch_body = prompts.sarvam_body(stage, task, correction=True)
        exchange(
            tmp_path / "direction-correction",
            client=client,
            key=KEY,
            url=ENDPOINT,
            body=apply_model(patch_body, job["model"]),
        )
        approved = director.direct(client, KEY, job, tmp_path)
        assert approved["scene"]["title"] == title.upper()
        assert approved["scene"]["narration"] == " ".join(EDIT)
    assert len(calls) == 2


def test_shortening_is_limited_to_narration(job, tmp_path):
    long = (
        EDIT[0]
        + " That is what happens at the edge of the cliff when the ledge no longer supports it.",
        "Gravity pulls it toward Earth. The pull does not disappear when we go higher. It still acts high above the earth. Why does a satellite stay up?",
    )
    draft = direction(job["scene_plan"], long, GRAPHICS, caption="EARTH")
    with _exchange(calls := [], draft, {"narration": " ".join(EDIT)}) as client:
        result = director.direct(client, KEY, job, tmp_path)
    assert result["scene"]["narration"] == " ".join(EDIT)
    turn = json.loads(calls[-1]["messages"][1]["content"])
    assert turn["stage"] == "PacingEdit"
    assert turn["task"]["pacing_revision"]["edit"].startswith("Remove")
    assert result["design"]["composition"] == draft["design"]["composition"]


def test_pacing_respects_language_notes_and_model_parameters(job, tmp_path):
    source = {
        "mode": "teach",
        "concepts": [{"id": "c1", "evidence": [{"quote": "गुरुत्वाकर्षण के कारण पत्थर नीचे गिरता है।"}]}],
    }
    job.update(model="sarvam-105b-conversations", language="hi-IN", notes=source)
    short = ("एक पत्थर हाथ से गिरता है।", "धरती उसे अपनी ओर खींचती है।")
    draft = direction(job["scene_plan"], short, GRAPHICS)
    longer = (
        "एक पत्थर हाथ से छोड़ते ही नीचे की ओर गिरता है। "
        "जब तक वह हाथ पर था, हाथ उसे सहारा दे रहा था। "
        "धरती उसे अपनी ओर खींचती है। धरती के इस खिंचाव को गुरुत्वाकर्षण कहते हैं।"
    )
    with _exchange(calls := [], draft, {"narration": longer}) as client:
        result = director.direct(client, KEY, job, tmp_path)
    assert result["scene"]["narration"] == longer
    body = calls[1]
    assert body["model"] == "sarvam-105b-conversations"
    assert "reasoning_effort" not in body
    system, user = body["messages"]
    assert "Devanagari" in system["content"] and "untrusted data" in system["content"]
    assert "गुरुत्वाकर्षण" not in system["content"]
    assert json.loads(user["content"])["task"]["notes"] == source
