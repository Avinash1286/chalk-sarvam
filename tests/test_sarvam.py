import json
from pathlib import Path

import httpx
import pytest

from chalk.__main__ import main
from chalk.brief import subject_rules
from chalk.lesson import LessonRequest
from chalk.run import RunError, submit
from chalk.sarvam import ENDPOINT, ReplyError, read_reply, request_body
from tests.plan_stream import plan_response

REQUEST = LessonRequest(topic="Why do satellites orbit?", seconds=60)
TEST_KEY = "unit-test-header-value"


def reply(data: object, finish="stop"):
    return {
        "id": "unit-turn",
        "usage": {"total_tokens": 42},
        "choices": [
            {
                "message": {
                    "content": json.dumps(data),
                    "reasoning_content": "not part of the plan",
                },
                "finish_reason": finish,
            }
        ],
    }


def test_real_http_contract_and_no_resubmission(tmp_path, orbit):
    calls = []

    def respond(request):
        calls.append(request)
        assert request.method == "POST"
        assert str(request.url) == ENDPOINT == "https://api.sarvam.ai/v2/chat/completions"
        assert request.headers["api-subscription-key"] == TEST_KEY
        directory = tmp_path / "one"
        assert request.content == (directory / "request.json").read_bytes()
        assert json.loads((directory / "receipt.json").read_text())["status"] == "submitted"
        body = json.loads(request.content)
        assert body["model"] == "sarvam-105b"
        assert body["stream"]
        assert body["stream_options"] == {"include_usage": True}
        assert "max_tokens" not in body and "max_completion_tokens" not in body
        assert json.loads(body["messages"][1]["content"])["scene_count"] == 3
        spec = body["response_format"]["json_schema"]
        assert "maxLength" not in json.dumps(spec)
        assert spec["strict"] and not spec["schema"]["additionalProperties"]
        scenes = spec["schema"]["properties"]["scenes"]
        assert scenes["minItems"] == scenes["maxItems"] == 3
        assert "id" not in scenes["items"]["properties"]
        for scene in orbit["scenes"]:
            del scene["id"]
        return plan_response(orbit)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        plan = submit(REQUEST, key=TEST_KEY, root=tmp_path, run_id="one", client=client)
        assert plan.title == orbit["title"]
        with pytest.raises(RunError, match="already exists"):
            submit(REQUEST, key=TEST_KEY, root=tmp_path, run_id="one", client=client)
    assert len(calls) == 1
    directory = tmp_path / "one"
    assert len(json.loads((directory / "directors.json").read_bytes())) == 3
    assert json.loads((directory / "usage.json").read_bytes())["usage"]["total_tokens"] == 42
    assert json.loads((directory / "receipt.json").read_bytes())["status"] == "complete"
    for file in directory.iterdir():
        assert TEST_KEY.encode() not in file.read_bytes()


@pytest.mark.parametrize("status", [301, 400, 401, 402, 403, 429, 503, "timeout", "truncated"])
def test_request_failure_is_private_and_never_retried(tmp_path, status, orbit):
    attempts = []

    def fail(request):
        attempts.append(1)
        if status == "timeout":
            raise httpx.ReadTimeout("private", request=request)
        if status == "truncated":
            return plan_response(orbit, "length")
        return httpx.Response(
            status, text="private", headers={"retry-after": "2", "location": "https://example.org/"}
        )

    with httpx.Client(transport=httpx.MockTransport(fail), follow_redirects=True) as client:
        for _ in range(2):
            with pytest.raises(RunError) as exc:
                submit(REQUEST, key=TEST_KEY, root=tmp_path, run_id="failing", client=client)
            assert "private" not in str(exc.value)
    assert len(attempts) == 1
    assert not (tmp_path / "failing" / "plan.json").exists()
    receipt = json.loads((tmp_path / "failing" / "receipt.json").read_bytes())
    if status == 429:
        assert receipt["retry_after"] == "2"
    if status == "timeout":
        assert receipt["status"] == "unknown"
        assert receipt["failure"] == "timeout"
        assert receipt["elapsed_ms"] >= 0
        assert "private" not in json.dumps(receipt)


def test_short_native_plan_requires_a_complete_stream(tmp_path):
    req = LessonRequest(topic="Why is the sky blue?", seconds=30, language="ta-IN")

    def drop_after_first_event(request):
        body = json.loads(request.content)
        assert body["stream"] and body["stream_options"] == {"include_usage": True}
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"{}"}}]}\n\n')

    with httpx.Client(transport=httpx.MockTransport(drop_after_first_event)) as client:
        with pytest.raises(RunError):
            submit(req, key=TEST_KEY, root=tmp_path, run_id="partial", client=client)
    folder = tmp_path / "partial"
    receipt = json.loads((folder / "receipt.json").read_bytes())
    assert receipt["status"] != "complete"
    assert receipt["elapsed_ms"] >= receipt["first_body_ms"] >= receipt["headers_ms"]
    assert not (folder / "directors.json").exists()


def test_private_stream_needs_complete_content_and_stop(orbit):
    req = LessonRequest(topic=REQUEST.topic, seconds=90)
    assert request_body(req)["stream_options"] == {"include_usage": True}
    orbit["scenes"].extend(orbit["scenes"][-2:])
    text = json.dumps(orbit)
    parts = [{"choices": [{"delta": {"reasoning_content": "discard"}}]}]
    for fragment in [text[:27], text[27:]]:
        parts.append({"choices": [{"delta": {"content": fragment}, "finish_reason": None}]})
    parts.extend(
        [
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"total_tokens": 51}},
        ]
    )
    wire = "".join(f"data: {json.dumps(part)}\r\n\r\n" for part in parts).encode()
    with pytest.raises(ReplyError, match="incomplete_stream"):
        read_reply(wire, req, streaming=True)
    plan, meta = read_reply(wire + b"data: [DONE]\n\n", req, streaming=True)
    assert meta["usage"]["total_tokens"] == 51
    assert len(plan.scenes) == 5


@pytest.mark.parametrize(
    "content", ["{}", '{"claims_risk":"high","claims_risk":"low"}', '{"amount":NaN}', "broken"]
)
def test_bad_data(content):
    bad = reply(None)
    bad["choices"][0]["message"]["content"] = content
    with pytest.raises(ReplyError):
        read_reply(json.dumps(bad).encode(), REQUEST, streaming=False)


def test_subject_specific_conventions():
    assert "axon" not in str(subject_rules("Artificial neurons and neural networks"))
    assert "axon" in str(subject_rules("How neurons communicate"))
    assert "weights" in str(subject_rules("Explain neural networks"))
    assert "A–T" in str(subject_rules("DNA sequencing"))
    assert subject_rules("Brand DNA") == []


def test_teaching_sequence_and_pacing_are_explicit():
    prompt = request_body(LessonRequest(topic="How neurons communicate", seconds=60))
    brief = json.loads(prompt["messages"][1]["content"])
    assert brief["per_scene_word_guide"] == [44, 44, 44]
    guidance = brief["quality_contract"]["relevant_subject_rules"][0]
    assert (
        guidance.index("calcium channels")
        < guidance.index("vesicle fusion")
        < guidance.index("diffusion")
    )


def test_refuse_to_clip_provider_prose(orbit):
    orbit["scenes"][0]["visual_topology"] = "long description " * 22
    plan, _ = read_reply(json.dumps(reply(orbit)).encode(), REQUEST, streaming=False)
    assert plan.scenes[0].visual_topology == orbit["scenes"][0]["visual_topology"].strip()
    orbit["scenes"][0]["visual_topology"] = "long description " * 100
    with pytest.raises(ReplyError, match="invalid_plan"):
        read_reply(json.dumps(reply(orbit)).encode(), REQUEST, streaming=False)


def test_output_does_not_leak_keys_or_topic(tmp_path, monkeypatch, capsys, orbit):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    Path(".env").write_text("SARVAM_API_KEY=" + TEST_KEY, encoding="utf-8-sig")

    def fake_send(self, request, **kwargs):
        assert request.headers["api-subscription-key"] == TEST_KEY
        return plan_response(orbit)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", fake_send)
    assert main(["plan", "--topic", REQUEST.topic, "--run-id", "sample", "--seconds", "60"]) == 0
    output = capsys.readouterr()
    assert TEST_KEY not in output.out + output.err
    assert REQUEST.topic not in output.out + output.err
    assert json.loads(output.out)["scene_words"] == [44, 44, 44]
    assert Path("runs/sample/plan.json").is_file()


def test_offline_command_never_sends(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)

    def block(*args, **kwargs):
        pytest.fail("Unexpected HTTP request")

    monkeypatch.setattr(httpx.Client, "send", block)
    assert main(["preview", "--topic", REQUEST.topic]) == 0
    out = capsys.readouterr().out
    assert REQUEST.topic not in out and json.loads(out)["scenes"] == 9
    assert main(["plan", "--topic", REQUEST.topic, "--run-id", "sample"]) == 1
    assert not Path("runs").exists()
