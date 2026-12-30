"""Offline replay of the high-risk review gate and the shared correction operation."""

import json
from copy import deepcopy

import httpx
import pytest

from chalk.lesson import LessonRequest
from chalk.models import CEREBRAS_ENDPOINT, CEREBRAS_MODELS
from chalk.planning import director_inputs, normalize_plan
from chalk.run import RunError, _encode
from chalk.sarvam import ENDPOINT, MODEL
from chalk.storyboard import prompts, workflow
from chalk.storyboard.review import check_script, correct_script, needs_review

KEY = "offline-script-review-header"


@pytest.fixture
def lesson(orbit):
    request = LessonRequest(topic="How do satellites stay in orbit?", seconds=60)
    orbit["scenes"][1]["claims_risk"] = "high"
    jobs = director_inputs(normalize_plan(orbit, request), request)
    directions = []
    for job, (first, last) in zip(
        jobs,
        (
            ("Drop a stone near the cliff.", "Gravity pulls the stone toward the ground."),
            ("Throw a stone sideways.", "Gravity pushes the stone away from Earth."),
            ("An orbit is a fall.", "The ground curves away as the stone falls."),
        ),
        strict=True,
    ):
        plan = job["scene_plan"]
        scene = dict(
            id=plan["id"],
            title=plan["title"].upper(),
            learning_goal=plan["micro_idea"],
            narration=f"{first} {last}",
            visual_explanation=plan["visual_topology"],
            accuracy_constraints=["Trace gravity toward Earth."],
            heading_beat_id="title",
            beats=[
                dict(
                    id="b1",
                    phrase=first,
                    illustration="The stone",
                    graphic_ids=["stone"],
                    painted_text=[],
                ),
                dict(
                    id="b2",
                    phrase=last,
                    illustration="Its path",
                    graphic_ids=["path"],
                    painted_text=[],
                ),
            ],
            claims_risk="high" if plan["id"] != "s01" else "low",
        )
        directions.append(dict(scene=scene, design={"master_prompt": plan["visual_topology"]}))
    return jobs, directions


def _client(calls, *answers, model=MODEL, reason="stop"):
    def reply(request):
        if model in CEREBRAS_MODELS:
            assert str(request.url) == CEREBRAS_ENDPOINT
            assert request.headers["authorization"] == f"Bearer {KEY}"
            assert "api-subscription-key" not in request.headers
        else:
            assert str(request.url) == ENDPOINT
        body = json.loads(request.content)
        assert body["model"] == model
        content = json.dumps(answers[len(calls)])
        calls.append(body)
        response = {"choices": [{"finish_reason": reason, "message": {"content": content}}]}
        if body.get("stream"):
            response["choices"][0]["delta"] = {"content": content}
            return httpx.Response(200, content=f"data: {json.dumps(response)}\n\ndata: [DONE]\n\n")
        return httpx.Response(200, json=response)

    return httpx.Client(transport=httpx.MockTransport(reply))


def _task(body):
    return json.loads(body["messages"][-1]["content"])["task"]


def _flag(sid="s02", quote="Gravity pushes the stone away from Earth."):
    return dict(
        issues=[
            dict(
                scene_id=sid,
                quote=quote,
                reasoning="Gravity attracts the stone toward Earth.",
                suggested_correction="Gravity pulls the stone toward Earth.",
            )
        ]
    )


def _corrected(directions):
    fixed = deepcopy(directions[1]["scene"])
    fixed["claims_risk"] = "low"
    fixed["narration"] = "Throw a stone sideways. Gravity pulls the stone toward Earth."
    fixed["beats"][1]["phrase"] = "Gravity pulls the stone"
    return fixed


def test_skip_low_risk_and_prevent_risk_downgrade(lesson, tmp_path):
    jobs, directions = lesson
    assert [needs_review(j, d) for j, d in zip(jobs, directions, strict=True)] == [
        False,
        True,
        True,
    ]
    directions[1]["scene"]["claims_risk"] = "low"
    assert needs_review(jobs[1], directions[1])
    jobs[1]["scene_plan"]["claims_risk"] = "low"
    directions[2]["scene"]["claims_risk"] = "low"
    with _client([]) as client:
        assert check_script(client, KEY, jobs, directions, tmp_path) == {"issues": []}
        with pytest.raises(RunError, match="Unexpected scene"):
            check_script(client, KEY, jobs, directions[::-1], tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("different_visual", [False, True])
@pytest.mark.parametrize("reason", ["stop", "length"])
def test_shared_review_releases_only_unaffected_and_replays_both_turns(
    lesson, tmp_path, different_visual, reason
):
    jobs, directions = lesson
    original = deepcopy(directions)
    fixed = _corrected(directions)
    if different_visual:
        fixed["beats"][1]["illustration"] = "The arc bends down toward Earth."
    calls = []
    with _client(calls, _flag(), {"scenes": [fixed]}, reason=reason) as client:
        for _ in range(2):
            review = check_script(client, KEY, jobs, directions, tmp_path)
            assert {i["scene_id"] for i in review["issues"]} == {"s02"}
            result = correct_script(client, KEY, jobs, directions, tmp_path, review)
            assert result[0] is directions[0] and result[2] is directions[2]
            assert result[1]["scene"]["claims_risk"] == "high"
            assert result[1]["scene"]["narration"] == fixed["narration"]
            assert result[1]["repaired"]
            assert result[1]["design"] is (None if different_visual else directions[1]["design"])
    assert directions == original
    assert len(calls) == 2
    review_task, repair_task = map(_task, calls)
    assert [s["id"] for s in review_task["scenes"]] == ["s02", "s03"]
    assert [s["id"] for s in repair_task["scenes"]] == ["s02"]
    assert [s["scene_id"] for s in repair_task["other_narration"]] == ["s01", "s03"]
    assert json.loads((tmp_path / "repairs.json").read_bytes())["scenes"] == [result[1]["scene"]]


@pytest.mark.parametrize("model", [MODEL, *sorted(CEREBRAS_MODELS)])
def test_note_excerpts_only_travel_with_their_scene(lesson, tmp_path, model):
    jobs, directions = lesson
    for job in jobs:
        job["model"] = model
        job["notes"] = {
            "mode": "teach",
            "concepts": [{"evidence": [{"page": 1, "quote": job["scene_plan"]["micro_idea"]}]}],
        }
    calls = []
    with _client(calls, _flag(), {"scenes": [_corrected(directions)]}, model=model) as client:
        review = check_script(client, KEY, jobs, directions, tmp_path)
        correct_script(client, KEY, jobs, directions, tmp_path, review)
    assert set(_task(calls[0])["cited_sources"]) == {"s02", "s03"}
    assert set(_task(calls[1])["cited_sources"]) == {"s02"}


@pytest.mark.parametrize(
    "bad", [_flag("s01", "Drop a stone near the cliff."), _flag(quote="Absent claim")]
)
def test_cannot_flag_a_released_scene_or_modify_a_quote(lesson, tmp_path, bad):
    jobs, directions = lesson
    calls = []
    with _client(calls, bad) as client:
        for _ in range(2):
            with pytest.raises(RunError, match="Invalid factual review"):
                check_script(client, KEY, jobs, directions, tmp_path)
    assert len(calls) == 1
    assert not (tmp_path / "review.json").exists()


@pytest.mark.parametrize("problem", ["scope", "cue", "subject"])
def test_bad_correction_cannot_replace_or_publish_the_scene(lesson, tmp_path, problem):
    jobs, directions = lesson
    fixed = _corrected(directions)
    if problem == "scope":
        fixed["id"] = "s01"
    elif problem == "cue":
        fixed["beats"][1]["phrase"] = "No corresponding speech"
    else:
        fixed["narration"] = "Wet fabric dries in sunlight. Heat speeds evaporation."
        fixed["beats"][0]["phrase"] = "Wet fabric"
        fixed["beats"][1]["phrase"] = "Heat speeds"
    calls = []
    with _client(calls, _flag(), {"scenes": [fixed]}) as client:
        review = check_script(client, KEY, jobs, directions, tmp_path)
        for _ in range(2):
            with pytest.raises(RunError, match="Invalid script correction"):
                correct_script(client, KEY, jobs, directions, tmp_path, review)
    assert len(calls) == 2
    assert not (tmp_path / "repairs.json").exists()


def test_paid_record_loss_does_not_authorize_another_review(lesson, tmp_path):
    jobs, directions = lesson
    calls = []
    with _client(calls, {"issues": []}) as client:
        review = check_script(client, KEY, jobs, directions, tmp_path)
        assert correct_script(client, KEY, jobs, directions, tmp_path, review) is directions
        with pytest.raises(RunError, match="Unverified script review"):
            correct_script(client, KEY, jobs, directions, tmp_path, _flag())
        (tmp_path / "review").rename(tmp_path / "previous-review")
        with pytest.raises(RunError, match="receipt missing"):
            check_script(client, KEY, jobs, directions, tmp_path)
    assert len(calls) == 1


def test_hindi_review_preserves_the_exact_spoken_cue_and_language(lesson, tmp_path):
    jobs, directions = lesson
    for job in jobs:
        job["language"] = "hi-IN"
        job["topic"] = "पृथ्वी के चारों तरफ उपग्रह कैसे घूमते हैं?"
    before = directions[1]["scene"]
    before["title"] = "पत्थर की गति"
    before["narration"] = "पत्थर को फेंकिए। पृथ्वी उसे दूर धकेलती है।"
    before["beats"][0]["phrase"] = "पत्थर को फेंकिए"
    before["beats"][1]["phrase"] = "पृथ्वी उसे"
    revised = deepcopy(before)
    revised["narration"] = "पत्थर को फेंकिए। पृथ्वी उसे अपनी ओर खींचती है।"
    flag = _flag(quote="पृथ्वी उसे दूर धकेलती है।")
    flag["issues"][0]["suggested_correction"] = "पृथ्वी उसे अपनी ओर खींचती है।"
    calls = []
    with _client(calls, flag, {"scenes": [revised]}) as client:
        review = check_script(client, KEY, jobs, directions, tmp_path)
        corrected = correct_script(client, KEY, jobs, directions, tmp_path, review)
    assert corrected[1]["scene"]["narration"] == revised["narration"]
    assert corrected[1]["scene"]["beats"][1]["phrase"] == "पृथ्वी उसे"
    assert corrected[1]["design"] is directions[1]["design"]
    assert all("Hindi" in request["messages"][0]["content"] for request in calls)


@pytest.fixture
def release(lesson, tmp_path, monkeypatch):
    """Run the scheduling and paid review code without starting image or voice work."""
    jobs, directions = lesson
    by_id = {d["scene"]["id"]: d for d in directions}

    def direct(client, key, job, root, **kwargs):
        return by_id[job["scene_plan"]["id"]]

    def freeze(job, scene, design, root, **kwargs):
        return (scene,)

    monkeypatch.setattr(workflow, "direct", direct)
    monkeypatch.setattr(workflow, "freeze_direction", freeze)
    return lambda client: dict(workflow.scenes(client, KEY, jobs, tmp_path, "high", 2, 2))


@pytest.mark.parametrize("invalid", [{}, {"issues": "bad"}, _flag(quote="Not spoken")])
def test_unusable_review_keeps_checked_scene_with_private_warning(
    lesson, release, tmp_path, invalid
):
    _, directions = lesson
    directions[1]["scene"] = dict(_corrected(directions), claims_risk="high")
    with _client(calls := [], invalid) as client:
        for _ in range(2):
            result = release(client)
            assert result["s02"] == directions[1]["scene"]
            assert result["s03"] == directions[2]["scene"]
        assert len(calls) == 1
        record = json.loads((tmp_path / "review.json").read_bytes())
        assert record["warning"] and not record["issues"]
        assert not (tmp_path / "correct-script").exists()
        (tmp_path / "review" / "response.bin").write_bytes(b"{}")
        with pytest.raises(RunError, match="corrupt"):
            release(client)
        assert len(calls) == 1


def test_malformed_entry_cannot_discard_a_verified_finding(lesson, release, tmp_path):
    _, directions = lesson
    findings = _flag()
    findings["issues"].append(_flag(quote="Never spoken")["issues"][0])
    fixed = _corrected(directions)
    fixed["beats"][1]["phrase"] = "A broken anchor"
    with _client(calls := [], findings, {"scenes": [fixed]}) as client:
        for _ in range(2):
            result = release(client)
            assert result["s02"]["narration"] == fixed["narration"]
            assert result["s02"]["beats"][1]["phrase"] == "Gravity pulls the stone toward Earth."
            assert result["s02"]["claims_risk"] == "high"
    assert len(calls) == 2
    assert len(_task(calls[1])["required_script_corrections"]) == 1
    assert json.loads((tmp_path / "review.json").read_bytes())["warning"]
    assert json.loads((tmp_path / "repairs.json").read_bytes())["warning"]


@pytest.mark.parametrize(
    "bad", ["same", "unrelated_edit", "changed_visual", "different_claim", "no_script"]
)
def test_verified_factual_error_is_never_released_unresolved(lesson, release, tmp_path, bad):
    _, directions = lesson
    fixed = _corrected(directions)
    fixed["beats"][1]["phrase"] = "Missing cue"
    if bad == "same":
        fixed = directions[1]["scene"]
    elif bad == "unrelated_edit":
        fixed = deepcopy(directions[1]["scene"])
        fixed["narration"] += " Look at the path."
    elif bad == "changed_visual":
        fixed["beats"][1]["illustration"] = "A different trajectory"
    elif bad == "different_claim":
        fixed["narration"] = "Throw a stone sideways. Nothing attracts it."
    else:
        fixed = {}
    with _client(calls := [], _flag(), {"scenes": [fixed]}) as client:
        for _ in range(2):
            with pytest.raises(RunError, match="Invalid script correction"):
                release(client)
    assert len(calls) == 2
    assert not (tmp_path / "repairs.json").exists()


def test_exact_quote_without_an_explanation_is_an_unresolved_finding(release, tmp_path):
    flag = _flag()
    del flag["issues"][0]["reasoning"]
    with _client(calls := [], flag) as client:
        with pytest.raises(RunError, match="Unresolved factual finding"):
            release(client)
    assert len(calls) == 1
    assert not (tmp_path / "review.json").exists()


@pytest.mark.parametrize("quote", ["the stone", "Gravity pushes the stone away from Earth."])
def test_a_negated_claim_can_keep_the_reviewers_exact_words(lesson, release, quote):
    _, directions = lesson
    fixed = deepcopy(directions[1]["scene"])
    fixed["narration"] = (
        "Throw a stone sideways. It is false that Gravity pushes the stone away from Earth. "
        "Gravity actually attracts it."
    )
    with _client([], _flag(quote=quote), {"scenes": [fixed]}) as client:
        assert release(client)["s02"]["narration"] == fixed["narration"]


@pytest.mark.parametrize(
    ("finish", "message", "recover"),
    [
        ("length", {"content": '{"issues":'}, True),
        ("stop", {"content": "not JSON"}, True),
        ("stop", {"content": ""}, True),
        ("stop", {"content": "", "refusal": "declined"}, False),
        ("content_filter", {"content": ""}, False),
        (None, {"content": ""}, False),
    ],
)
def test_only_completed_creative_answers_are_recoverable(
    lesson, release, tmp_path, finish, message, recover
):
    _, directions = lesson
    directions[1]["scene"] = dict(_corrected(directions), claims_risk="high")
    calls = []

    def reply(request):
        calls.append(request)
        return httpx.Response(
            200, json={"choices": [{"finish_reason": finish, "message": message}]}
        )

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        for _ in range(2):
            if recover:
                assert release(client)["s02"] == directions[1]["scene"]
            else:
                with pytest.raises(RunError, match="FastScriptReview failed"):
                    release(client)
    assert len(calls) == 1
    assert (tmp_path / "review.json").exists() is recover


def test_unsettled_review_blocks_fallback_and_new_submissions(release, tmp_path):
    calls = []

    def unavailable(request):
        calls.append(request)
        return httpx.Response(503)

    with httpx.Client(transport=httpx.MockTransport(unavailable)) as client:
        with pytest.raises(RunError, match="HTTP 503"):
            release(client)
        with pytest.raises(RunError, match="Unsettled"):
            release(client)
    assert len(calls) == 1
    assert not (tmp_path / "review.json").exists()


def test_legacy_review_receipts_replay_only_exact_wire(lesson, tmp_path, monkeypatch):
    jobs, directions = lesson
    original = prompts.sarvam_body

    def legacy(*args, **kwargs):
        return original(*args, **kwargs, legacy_limits=True)

    fixed = _corrected(directions)
    fixed["handoff_question"] = "How far " + "will the stone go " * 12 + "next?"
    with _client(calls := [], _flag(), {"scenes": [fixed]}) as client:
        monkeypatch.setattr(prompts, "sarvam_body", legacy)
        findings = check_script(client, KEY, jobs, directions, tmp_path)
        corrected = correct_script(client, KEY, jobs, directions, tmp_path, findings)
        monkeypatch.setattr(prompts, "sarvam_body", original)
        assert "maxLength=1200" in json.dumps(calls[0]["response_format"])
        assert "maxLength=1800" in json.dumps(calls[1]["response_format"])
        assert check_script(client, KEY, jobs, directions, tmp_path) == findings
        assert corrected[1]["scene"]["handoff_question"] == fixed["handoff_question"]
        assert correct_script(client, KEY, jobs, directions, tmp_path, findings) == corrected
        # Older code retained only the first 160 characters in the derived file.
        # The actual paid model response is still complete.
        corrected[1]["scene"]["handoff_question"] = fixed["handoff_question"][:160]
        (tmp_path / "repairs.json").write_bytes(_encode({"scenes": [corrected[1]["scene"]]}))
        assert correct_script(client, KEY, jobs, directions, tmp_path, findings) == corrected
        path = tmp_path / "review" / "request.json"
        path.write_bytes(path.read_bytes() + b" ")
        with pytest.raises(RunError, match="request changed"):
            check_script(client, KEY, jobs, directions, tmp_path, allow_fallback=True)
    assert len(calls) == 2
