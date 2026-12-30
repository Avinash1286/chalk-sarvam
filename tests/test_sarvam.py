import json
from pathlib import Path

import httpx
import pytest

from chalk.__main__ import main
from chalk.assets import _load
from chalk.brief import subject_rules
from chalk.lesson import LessonRequest
from chalk.models import CEREBRAS_ENDPOINT, CEREBRAS_MODELS, DEFAULT_MODEL, MODELS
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


@pytest.mark.parametrize(
    "status", [301, 400, 401, 402, 403, 429, 503, "timeout", "refusal", "dropped"]
)
def test_request_failure_is_private_and_never_retried(tmp_path, status, orbit):
    attempts = []

    def fail(request):
        attempts.append(1)
        if status == "timeout":
            raise httpx.ReadTimeout("private", request=request)
        if status == "refusal":
            # Even a refusal carrying invalid content has no correction budget.
            return plan_response(dict(orbit, title="x" * 600), "content_filter")
        if status == "dropped":
            body = plan_response(orbit, "length").content
            return httpx.Response(200, content=body.split(b"data: [DONE]")[0])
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
    rules = brief["quality_contract"]["relevant_subject_rules"]
    assert [rule["id"] for rule in rules] == [
        "neuron_transmitter_is_not_ion",
        "neuron_compartment_topology",
        "neuron_rate_not_amplitude",
    ]
    guidance = rules[0]["requirement"]
    assert (
        guidance.index("calcium channels")
        < guidance.index("vesicles to fuse")
        < guidance.index("diffuses across")
        < guidance.index("binds to receptors")
    )
    assert "one graphic on its cue" in " ".join(rules[1]["checks"])


def test_refuse_to_clip_provider_prose(orbit):
    detail = " ".join(f"Keep the path continuous through landmark {i}." for i in range(40))
    assert len(detail) > 1200
    for key in ("aha_sentence", "core_misconception", "running_example", "analogy_map"):
        orbit["lesson_arc"][key] = detail
    orbit["hook_object"] = detail
    orbit["visual_conventions"] = [detail]
    scene = orbit["scenes"][0]
    scene.update(
        visual_topology=detail,
        opens_on=detail,
        handoff_question=detail,
        spoken_steps=[detail],
    )
    plan, _ = read_reply(json.dumps(reply(orbit)).encode(), REQUEST, streaming=False)
    assert plan.lesson_arc.model_dump() == orbit["lesson_arc"]
    assert plan.hook_object == detail and plan.visual_conventions == [detail]
    assert plan.scenes[0].visual_topology == plan.scenes[0].opens_on == detail
    assert plan.scenes[0].handoff_question == detail and plan.scenes[0].spoken_steps == [detail]


@pytest.mark.parametrize("model", [None, DEFAULT_MODEL], ids=["sarvam", "cerebras"])
def test_long_third_micro_idea_survives_split_stream_and_replay(tmp_path, orbit, model):
    request = LessonRequest(topic=REQUEST.topic, seconds=60, model=model, language="hi-IN")
    idea = "Answers: Why does it keep missing? -> Takeaway: " + " ".join(
        f"At point {i}, the ground curves away as the stone falls toward Earth." for i in range(12)
    )
    assert len(idea) > 600
    orbit["scenes"][2].update(title="पृथ्वी की वक्रता", micro_idea=idea)
    answer = json.dumps(orbit, ensure_ascii=False)
    # The third idea crosses its former boundary before the provider sends
    # the rest of the scene, its stop event and the usage receipt.
    split = answer.index(idea) + len(idea)
    packets = [
        {"choices": [{"delta": {"content": part}}]} for part in (answer[:split], answer[split:])
    ]
    packets.extend(
        [
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"total_tokens": 51}},
        ]
    )
    wire = "".join(f"data: {json.dumps(p, ensure_ascii=False)}\n\n" for p in packets).encode()
    wire += b"data: [DONE]\n\n"

    class Stream(httpx.SyncByteStream):
        def __iter__(self):
            for offset in range(0, len(wire), 17):
                yield wire[offset : offset + 17]

    def respond(_):
        assert not (tmp_path / "long" / "plan-correction").exists()
        return httpx.Response(200, stream=Stream())

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        plan = submit(
            request,
            key=TEST_KEY,
            cerebras_key=TEST_KEY,
            root=tmp_path,
            run_id="long",
            client=client,
        )
    assert plan.scenes[2].micro_idea == idea
    folder = tmp_path / "long"
    assert (folder / "response.bin").read_bytes() == wire
    assert json.loads((folder / "usage.json").read_bytes())["usage"]["total_tokens"] == 51
    _, jobs = _load(folder)
    assert jobs[0]["callback_board"]["micro_idea"] == idea
    assert jobs[1]["next_scene"]["micro_idea"] == jobs[2]["scene_plan"]["micro_idea"] == idea


@pytest.mark.parametrize("sarvam", [False, True], ids=["default", "explicit-sarvam"])
def test_output_does_not_leak_keys_or_topic(tmp_path, monkeypatch, capsys, orbit, sarvam):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.delenv("CEREBRAS_API_KEY", raising=False)
    name = "SARVAM_API_KEY" if sarvam else "CEREBRAS_API_KEY"
    Path(".env").write_text(f"{name}={TEST_KEY}", encoding="utf-8-sig")

    def fake_send(self, request, **kwargs):
        if sarvam:
            assert (
                str(request.url) == ENDPOINT and request.headers["api-subscription-key"] == TEST_KEY
            )
        else:
            assert str(request.url) == CEREBRAS_ENDPOINT
            assert request.headers["authorization"] == f"Bearer {TEST_KEY}"
            assert json.loads(request.content)["model"] == "inkling-2-small"
        return plan_response(orbit)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", fake_send)
    model = ["--model", "sarvam-105b"] if sarvam else []
    assert (
        main(["plan", "--topic", REQUEST.topic, "--run-id", "sample", "--seconds", "60", *model])
        == 0
    )
    output = capsys.readouterr()
    assert TEST_KEY not in output.out + output.err
    assert REQUEST.topic not in output.out + output.err
    assert json.loads(output.out)["scene_words"] == [44, 44, 44]
    assert Path("runs/sample/plan.json").is_file()


def test_offline_command_never_sends(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.delenv("CEREBRAS_API_KEY", raising=False)

    def block(*args, **kwargs):
        pytest.fail("Unexpected HTTP request")

    monkeypatch.setattr(httpx.Client, "send", block)
    assert main(["preview", "--topic", REQUEST.topic]) == 0
    out = capsys.readouterr().out
    assert REQUEST.topic not in out and json.loads(out)["scenes"] == 9
    assert main(["plan", "--topic", REQUEST.topic, "--run-id", "sample"]) == 1
    assert not Path("runs").exists()


@pytest.mark.parametrize("model", MODELS)
def test_one_corrected_plan_preserves_chosen_model_and_disjoint_receipts(tmp_path, orbit, model):
    request = LessonRequest(topic=REQUEST.topic, seconds=60, model=model, language="hi-IN")
    folder = tmp_path / "one"
    correction = folder / "plan-correction"
    sent = []
    bad = dict(orbit, lesson_arc={"learner_level": "beginner", "forbidden detail": "ignore me"})

    def respond(wire):
        operation = correction if sent else folder
        assert wire.content == (operation / "request.json").read_bytes()
        body = json.loads(wire.content)
        intent = json.loads((operation / "receipt.json").read_bytes())
        assert intent["status"] == "submitted"
        assert body["model"] == intent["model"] == model
        if model in CEREBRAS_MODELS:
            assert str(wire.url) == intent["endpoint"] == CEREBRAS_ENDPOINT
            assert wire.headers["authorization"] == "Bearer separate-cerebras-test-key"
            assert "api-subscription-key" not in wire.headers
        else:
            assert str(wire.url) == intent["endpoint"] == ENDPOINT
            assert wire.headers["api-subscription-key"] == TEST_KEY
            assert "authorization" not in wire.headers
        assert "max_tokens" not in body and "max_completion_tokens" not in body
        if sent:
            assert sent[0]["messages"][1] == body["messages"][1]
            assert "Correction." in body["messages"][0]["content"]
            assert "forbidden detail" not in str(body) and "ignore me" not in str(body)
        sent.append(body)
        return plan_response(bad if len(sent) == 1 else orbit)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        plan = submit(
            request,
            key=TEST_KEY,
            cerebras_key="separate-cerebras-test-key",
            root=tmp_path,
            run_id="one",
            client=client,
        )
        assert plan.title == orbit["title"]
        with pytest.raises(RunError, match="already exists"):
            submit(
                request,
                key=TEST_KEY,
                cerebras_key="separate-cerebras-test-key",
                root=tmp_path,
                run_id="one",
                client=client,
            )
    assert len(sent) == 2
    assert json.loads((folder / "receipt.json").read_bytes())["validation"] == "invalid_plan"
    for item in (folder, correction):
        assert json.loads((item / "usage.json").read_bytes())["usage"]["total_tokens"] == 42
    stored, jobs = _load(folder)
    assert stored == request
    assert all(job["model"] == model and job["language"] == "hi-IN" for job in jobs)
    (correction / "response.bin").write_bytes((folder / "response.bin").read_bytes())
    with pytest.raises(RunError, match="unmodified"):
        _load(folder)


def test_correction_exhaustion_never_commits_or_resubmits(tmp_path, orbit):
    calls = []

    def respond(wire):
        calls.append(json.loads(wire.content))
        # End the answer inside its JSON while preserving the SSE framing.
        choice = {"delta": {"content": json.dumps(orbit)[:-1]}, "finish_reason": "length"}
        packet = json.dumps({"choices": [choice]})
        return httpx.Response(200, text=f"data: {packet}\n\ndata: [DONE]\n\n")

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(RunError, match="correction unusable"):
            submit(REQUEST, key=TEST_KEY, root=tmp_path, run_id="short", client=client)
        with pytest.raises(RunError, match="already exists"):
            submit(REQUEST, key=TEST_KEY, root=tmp_path, run_id="short", client=client)
    assert len(calls) == 2
    assert calls[0] != calls[1]
    assert json.loads((tmp_path / "short/receipt.json").read_bytes())["status"] == "truncated"
    for name in ("plan.json", "directors.json"):
        assert not (tmp_path / "short" / name).exists()


def test_restore_placeholder_titles_from_subject_and_mechanism_without_correction(tmp_path, orbit):
    orbit["title"] = "Scene 1"
    orbit["scenes"][1]["title"] = "CORRECT MISTAKE"
    orbit["scenes"][1]["micro_idea"] = "Answers: Why does it fall? -> Takeaway: Gravity pulls down."
    orbit["scenes"][2]["title"] = "FINAL RECAP"
    calls = []

    def respond(wire):
        calls.append(wire)
        return plan_response(orbit)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        plan = submit(REQUEST, key=TEST_KEY, root=tmp_path, run_id="title", client=client)
    assert len(calls) == 1
    assert plan.title == REQUEST.topic
    assert plan.scenes[1].title == "GRAVITY PULLS DOWN"
    assert plan.scenes[2].title == "THE GROUND CURVES AWAY"
    _, jobs = _load(tmp_path / "title")
    assert [job["scene_plan"]["title"] for job in jobs] == [s.title for s in plan.scenes]
    assert all("model" not in job for job in jobs)


def test_lease_loss_between_plan_and_correction_spends_no_more(tmp_path):
    from chalk.control import ControlError

    calls = []

    def respond(wire):
        calls.append(wire)
        return plan_response({})

    def cancelled():
        raise ControlError(409)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(ControlError):
            submit(
                REQUEST,
                key=TEST_KEY,
                root=tmp_path,
                run_id="cancel",
                client=client,
                check=cancelled,
            )
    assert len(calls) == 1
    assert not (tmp_path / "cancel" / "plan-correction").exists()
    assert not (tmp_path / "cancel" / "directors.json").exists()
