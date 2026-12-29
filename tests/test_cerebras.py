import json
from copy import deepcopy

import httpx
import pytest

from chalk.assets import _load
from chalk.authoring import cerebras_reply
from chalk.lesson import LessonRequest
from chalk.models import CEREBRAS_ENDPOINT, CEREBRAS_MODELS, SARVAM_ENDPOINT, apply_model
from chalk.paid import exchange
from chalk.run import RunError, submit
from chalk.sarvam import ReplyError, read_completion, read_reply, request_body
from tests.plan_stream import plan_response
from tests.test_source_planner import cited, material


@pytest.mark.parametrize("model", ["inkling-2-small", "sarvam-105b"])
def test_shared_planner_describes_visible_changes_without_nested_reveals(model):
    lesson = LessonRequest(topic="How does a lever work?", seconds=60, model=model)
    prompt = " ".join(request_body(lesson)["messages"][0]["content"].split())
    assert "both gaps in each view" in prompt and "opposite anchor" in prompt
    assert "neither enclose an earlier one nor sit inside it" in prompt


@pytest.mark.parametrize("model", sorted(CEREBRAS_MODELS))
def test_cerebras_schema_keeps_strict_structure_without_provider_incompatible_rules(model):
    lesson = LessonRequest(topic="Why does a shadow grow?", seconds=60, model=model)
    request = request_body(lesson)
    assert "stream_options" not in request and request["stream"]
    assert request["reasoning_effort"] == ("high" if model == "inkling-2-small" else "low")
    assert not {"max_tokens", "max_completion_tokens"} & request.keys()
    if model == "inkling-2-small":
        assert "frequency_penalty" not in request
        assert "frequency_penalty" not in request_body(lesson, feedback="Use all three scenes.")
    else:
        assert request["frequency_penalty"] == 0.025
    spec = request["response_format"]["json_schema"]
    assert spec["strict"]
    scenes = spec["schema"]["properties"]["scenes"]
    assert scenes["type"] == "object"
    assert list(scenes["properties"]) == scenes["required"] == ["s01", "s02", "s03"]
    assert all(prop == {"$ref": "#/$defs/Scene"} for prop in scenes["properties"].values())

    def check(node):
        assert (
            not {"minLength", "maxLength", "pattern", "format", "minItems", "maxItems"}
            & node.keys()
        )
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            for child in node["properties"].values():
                check(child)
        if "items" in node:
            check(node["items"])
        for definition in node.get("$defs", {}).values():
            check(definition)

    check(spec["schema"])
    schema = spec["schema"]
    schema["properties"]["format"] = {"type": "string", "pattern": "x"}
    original = deepcopy(request)
    projection = apply_model(request, model)["response_format"]["json_schema"]["schema"]
    assert projection["properties"]["format"] == {"type": "string"}
    assert original == request


@pytest.mark.parametrize("seconds", [30, 60, 90, 120, 180, 240, 300])
def test_required_scene_keys_keep_one_source_aware_definition(seconds):
    lesson = LessonRequest(
        topic="Orbit", model="inkling-2-small", seconds=seconds, notes=material()
    )
    body = request_body(lesson, feedback="Complete the full sequence.")
    schema = body["response_format"]["json_schema"]["schema"]
    scenes = schema["properties"]["scenes"]
    assert scenes["required"] == [f"s{i:02}" for i in range(1, lesson.scene_count + 1)]
    assert scenes["additionalProperties"] is False
    board = schema["$defs"]["Scene"]
    assert board["properties"]["source_ids"]["items"]["enum"] == ["c2", "c7"]
    assert board["required"][-1] == "visual_topology"
    assert "spoken_steps" in board["required"]
    assert schema["required"][-2:] == ["scenes", "visual_conventions"]
    conventions = schema["properties"]["visual_conventions"]
    assert conventions["additionalProperties"] is False
    assert conventions["required"] == ["recurring_subjects", "viewpoint", "color_key"]


def test_named_scenes_replay_in_numeric_order_with_their_own_sources(tmp_path, orbit):
    req = LessonRequest(
        topic="Why do satellites orbit?", seconds=60, model="inkling-2-small", notes=material()
    )
    plan = cited(orbit)
    boards = plan["scenes"]
    plan["visual_conventions"] = ["Round planet", "Top view", "Blue planet"]
    wire = {
        **plan,
        "scenes": {"s03": boards[2], "s01": boards[0], "s02": boards[1]},
        "visual_conventions": {
            "color_key": "Blue planet",
            "recurring_subjects": "Round planet",
            "viewpoint": "Top view",
        },
    }
    response = plan_response(wire)
    with httpx.Client(transport=httpx.MockTransport(lambda _: response)) as client:
        result = submit(
            req, key="", cerebras_key="test-only", root=tmp_path, run_id="keyed", client=client
        )
    stored, jobs = _load(tmp_path / "keyed")
    assert stored == req
    assert [scene.id for scene in result.scenes] == ["s01", "s02", "s03"]
    assert [scene.source_ids for scene in result.scenes] == [["c2"], ["c2", "c7"], ["c7"]]
    assert result.visual_conventions == plan["visual_conventions"]
    assert len(jobs) == 3
    assert result == read_reply(plan_response(plan).content, req, streaming=True)[0]


@pytest.mark.parametrize("keys", [["s01"], ["s01", "s03", "s04"], ["s01", "s02", "s03", "s04"]])
def test_missing_or_extra_scenes_never_reach_directors(keys, orbit):
    req = LessonRequest(topic="Orbit", seconds=60, model="inkling-2-small")
    wire = {**orbit, "scenes": {key: orbit["scenes"][0] for key in keys}}
    with pytest.raises(ReplyError, match="invalid_plan") as error:
        read_reply(plan_response(wire).content, req, streaming=True)
    assert error.value.feedback == "Supply exactly these scene keys: s01, s02, s03."
    assert error.value.metadata["usage"]["total_tokens"] == 42


@pytest.mark.parametrize("stream", [True, False])
def test_cerebras_redaction_keeps_content_and_usage_and_checks_model(stream):
    model = "qwen-3.8-27b"
    msg = {"content": '{"topic":"water"}', "reasoning_content": "private"}
    choice = {"finish_reason": "stop", "delta" if stream else "message": msg}
    envelope = {
        "choices": [choice],
        "model": model,
        "reasoning_details": ["private"],
        "usage": {"completion_tokens_details": {"reasoning_tokens": 12}},
    }
    raw = json.dumps(envelope).encode()
    if stream:
        raw = (
            b'data: {"choices":[{"delta":{"reasoning":"private"}}]}\r\n\r\ndata: '
            + raw
            + b"\n\ndata: [DONE]\n\n"
        )
    clean = cerebras_reply(raw, model, streaming=stream)
    assert b"private" not in clean
    data, usage = read_completion(clean, streaming=stream)
    assert data == {"topic": "water"}
    assert usage["usage"] == envelope["usage"]
    with pytest.raises(ReplyError, match="model_mismatch"):
        cerebras_reply(raw, "inkling-2-small", streaming=stream)


@pytest.mark.parametrize(
    "url,model", [(CEREBRAS_ENDPOINT, "qwen38-27b"), (SARVAM_ENDPOINT, "qwen-3.8-27b")]
)
def test_provider_mix_up_makes_no_request(tmp_path, url, model):
    with httpx.Client(transport=httpx.MockTransport(lambda req: pytest.fail())) as client:
        with pytest.raises(RunError, match="Invalid provider"):
            exchange(tmp_path / "call", client=client, key="unused", url=url, body={"model": model})
    assert not list(tmp_path.iterdir())


def test_cerebras_receipt_cannot_be_relabelled_sarvam(tmp_path, orbit):
    brief = LessonRequest(topic="Why do satellites orbit?", seconds=60, model="gpt-oss-120b")
    with httpx.Client(transport=httpx.MockTransport(lambda r: plan_response(orbit))) as client:
        submit(
            brief,
            key="",
            cerebras_key="only-cerebras-test",
            client=client,
            root=tmp_path,
            run_id="sample",
        )
    folder = tmp_path / "sample"
    assert _load(folder)[0] == brief
    receipt = folder / "receipt.json"
    row = json.loads(receipt.read_bytes())
    row["endpoint"] = SARVAM_ENDPOINT
    receipt.write_text(json.dumps(row))
    with pytest.raises(RunError, match="unmodified"):
        _load(folder)


def test_provider_rejection_does_not_cross_retry(tmp_path):
    brief = LessonRequest(topic="Why does ice float?", seconds=30, model="inkling-2-small")
    calls = []

    def reject(req):
        calls.append(str(req.url))
        return httpx.Response(429, headers={"retry-after": "12"})

    with httpx.Client(transport=httpx.MockTransport(reject)) as client:
        with pytest.raises(RunError, match="Cerebras HTTP 429"):
            submit(
                brief,
                key="test-sarvam",
                cerebras_key="test-cerebras",
                client=client,
                root=tmp_path,
                run_id="busy",
            )
    assert calls == [CEREBRAS_ENDPOINT]
    receipt = json.loads((tmp_path / "busy/receipt.json").read_bytes())
    assert receipt["status"] == "rejected" and receipt["retry_after"] == "12"
