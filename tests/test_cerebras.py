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
from chalk.sarvam import ReplyError, read_completion, request_body
from tests.plan_stream import plan_response


@pytest.mark.parametrize("model", sorted(CEREBRAS_MODELS))
def test_cerebras_schema_keeps_strict_structure_without_provider_incompatible_rules(model):
    lesson = LessonRequest(topic="Why does a shadow grow?", seconds=60, model=model)
    request = request_body(lesson)
    assert "stream_options" not in request and request["stream"]
    assert request["reasoning_effort"] == ("high" if model == "inkling-2-small" else "low")
    assert not {"max_tokens", "max_completion_tokens"} & request.keys()
    spec = request["response_format"]["json_schema"]
    assert spec["strict"]
    assert "Exactly 3 items" in spec["schema"]["properties"]["scenes"]["description"]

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

    check(spec["schema"])
    schema = spec["schema"]
    schema["properties"]["format"] = {"type": "string", "pattern": "x"}
    original = deepcopy(request)
    projection = apply_model(request, model)["response_format"]["json_schema"]["schema"]
    assert projection["properties"]["format"] == {"type": "string"}
    assert original == request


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
