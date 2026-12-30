import io
import json
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image

from chalk import pruna
from chalk.run import RunError

KEY = "private-test-key"
PROMPT = '{"board":"Light rays · आकाश"}'
ACCEPT = {"id": "p-1", "model": "p-image-2", "get_url": "https://untrusted.invalid/p-1"}
DELIVERY = "/v1/predictions/delivery/images/opaque/output.png"
SUCCESS = {"id": "p-1", "status": "succeeded", "generation_url": DELIVERY}


def png(size=pruna.SIZE):
    out = io.BytesIO()
    Image.new("RGB", size, "#fff").save(out, "PNG")
    return out.getvalue()


def image_response(data):
    return httpx.Response(200, content=data, headers={"content-type": "image/png"})


def generate(directory, replies, calls, *, quality="high", prompt=PROMPT):
    def respond(request):
        assert request.url.host == "api.pruna.ai"
        assert request.url.scheme == "https" and request.headers["apikey"] == KEY
        calls.append(request)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(200, json=reply) if isinstance(reply, dict) else reply

    with httpx.Client(transport=httpx.MockTransport(respond), follow_redirects=True) as client:
        return pruna.generate(
            client=client, key=KEY, prompt=prompt, quality=quality, directory=directory
        )


def receipt(directory):
    return json.loads((directory / "receipt.json").read_bytes())


@pytest.fixture
def poll_clock(monkeypatch):
    waits = []
    clock = SimpleNamespace(
        monotonic=lambda: sum(waits), sleep=waits.append, perf_counter=lambda: sum(waits)
    )
    monkeypatch.setattr(pruna, "time", clock)
    return waits


def test_long_healthy_prediction_and_separate_throttles_complete_once(tmp_path, poll_clock):
    data, calls = png(), []
    replies = [
        ACCEPT,
        *[{"status": phase} for phase in ("queued", "pending", "starting")],
        *[{"status": "processing"}] * 120,
        httpx.Response(429, headers={"Retry-After": "65"}),
        {"status": "processing"},
        httpx.Response(503, headers={"Retry-After": "65"}),
        SUCCESS,
        image_response(data),
    ]
    assert generate(tmp_path, replies, calls) == data
    assert poll_clock == [1] * 123 + [65, 1, 65]
    assert receipt(tmp_path)["status"] == "complete"
    assert sum(r.method == "POST" for r in calls) == 1
    assert {r.url.path for r in calls[1:-1]} == {"/v1/predictions/status/p-1"}


def test_persistent_status_errors_are_bounded_and_can_resume(tmp_path, poll_clock):
    data, calls = png(), []
    replies = [ACCEPT, *(httpx.Response(503, headers={"Retry-After": "60"}) for _ in range(2))]
    with pytest.raises(RunError, match="Pruna status HTTP 503"):
        generate(tmp_path, replies, calls)
    assert poll_clock == [60]
    assert receipt(tmp_path)["status"] == "accepted"
    assert generate(tmp_path, [SUCCESS, image_response(data)], calls) == data
    assert sum(r.method == "POST" for r in calls) == 1


@pytest.mark.parametrize(("quality", "mode"), [("high", "quality"), ("medium", "speed")])
def test_board_and_cache(tmp_path, monkeypatch, quality, mode):
    waits = []
    monkeypatch.setattr(pruna.time, "sleep", waits.append)
    data, calls = png(), []
    replies = [
        httpx.Response(201, json=ACCEPT),
        {"status": "processing"},
        httpx.Response(429, headers={"Retry-After": "3"}),
        SUCCESS,
        image_response(data),
    ]
    assert generate(tmp_path, replies, calls, quality=quality) == data
    assert waits == [1, 3]
    assert generate(tmp_path, [], calls, quality=quality) == (tmp_path / "board.png").read_bytes()
    assert json.loads(calls[0].content) == {
        "input": {
            "prompt": PROMPT,
            "mode": mode,
            "output_format": "png",
            "aspect_ratio": "custom",
            "width": 1536,
            "height": 864,
            "prompt_upsampling": True,
            "enable_safety_filter": True,
        }
    }
    assert calls[0].headers["model"] == "p-image-2"
    assert calls[0].content == (tmp_path / "request.json").read_bytes()
    assert [(r.method, r.url.path) for r in calls] == [
        ("POST", "/v1/predictions"),
        *(("GET", "/v1/predictions/status/p-1"),) * 3,
        ("GET", DELIVERY),
    ]
    assert receipt(tmp_path)["status"] == "complete"
    assert receipt(tmp_path)["elapsed_ms"] >= 0
    assert all(KEY.encode() not in f.read_bytes() for f in tmp_path.iterdir())


@pytest.mark.parametrize(
    "reply",
    [
        httpx.ReadTimeout("interrupted"),
        httpx.Response(503),
        httpx.Response(422, json={"reason": KEY}),
        {"id": "../escape"},
        {"id": "p-1", "model": "other"},
        {"unexpected": "body"},
    ],
)
def test_uncertain_submission_never_retried(tmp_path, reply):
    calls = []
    with pytest.raises(RunError):
        generate(tmp_path, [reply], calls)
    with pytest.raises(RunError):
        generate(tmp_path, [], calls)
    assert [r.method for r in calls] == ["POST"]
    assert all(KEY.encode() not in f.read_bytes() for f in tmp_path.iterdir())


def test_gets_resume_after_disconnect(tmp_path):
    calls = []
    for replies in [[ACCEPT], [SUCCESS]]:
        with pytest.raises(RunError, match="Resume"):
            generate(tmp_path, [*replies, httpx.ReadTimeout("interrupted")], calls)
        assert receipt(tmp_path)["prediction_id"] == "p-1"
        assert receipt(tmp_path)["status"] == "accepted"
    data = png()
    state = {"status": "succeeded", "output": ["https://api.pruna.ai" + DELIVERY]}
    assert generate(tmp_path, [state, image_response(data)], calls) == data
    assert sum(r.method == "POST" for r in calls) == 1


def test_interrupted_acceptance_publish_restores_exact_response(tmp_path, monkeypatch):
    calls = []
    raw = b'{  "id" : "p-1" }'
    save = pruna._save

    def interrupted(path, data):
        if path.name == "accepted.json":
            raise OSError("interrupted")
        save(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(pruna, "_save", interrupted)
        with pytest.raises(OSError):
            generate(tmp_path, [httpx.Response(201, content=raw)], calls)
    assert receipt(tmp_path)["prediction_id"] == "p-1"
    generate(tmp_path, [SUCCESS, image_response(png())], calls)
    assert (tmp_path / "accepted.json").read_bytes() == raw
    assert "pending_reply" not in receipt(tmp_path)
    assert sum(r.method == "POST" for r in calls) == 1


def test_claim_without_receipt_prevents_paid_submission(tmp_path):
    (tmp_path / "request.json").write_bytes(b"")
    with pytest.raises(RunError, match="Incomplete Pruna record"):
        generate(tmp_path, [], [])


def test_terminal_failure_saved(tmp_path):
    calls = []
    with pytest.raises(RunError):
        generate(tmp_path, [ACCEPT, {"id": "p-1", "status": "failed"}], calls)
    assert receipt(tmp_path)["status"] == "failed"
    with pytest.raises(RunError):
        generate(tmp_path, [], calls)
    assert len(calls) == 2


@pytest.mark.parametrize(
    "status",
    [
        {**SUCCESS, "id": "foreign"},
        {**SUCCESS, "generation_url": "https://api.pruna.ai.evil.invalid" + DELIVERY},
        {**SUCCESS, "generation_url": DELIVERY + "/../secrets"},
        {**SUCCESS, "generation_url": DELIVERY + "?extra"},
        httpx.Response(302, headers={"location": "https://untrusted.invalid/"}),
        httpx.Response(429, headers={"Retry-After": "300"}),
    ],
)
def test_untrusted_or_delayed_status_never_followed(tmp_path, status):
    calls = []
    with pytest.raises(RunError):
        generate(tmp_path, [ACCEPT, status], calls)
    assert len(calls) == 2


@pytest.mark.parametrize("file", ["board.png", "accepted.json", "request.json"])
def test_mismatched_or_corrupt_cache_refused(tmp_path, file):
    generate(tmp_path, [ACCEPT, SUCCESS, image_response(png())], [])
    with pytest.raises(RunError, match="request changed"):
        generate(tmp_path, [], [], prompt='{"different":true}')
    (tmp_path / file).write_bytes(b"tampered")
    with pytest.raises(RunError):
        generate(tmp_path, [], [])


def test_invalid_images_never_published(tmp_path, monkeypatch):
    calls = []
    for data in [b"invalid", png((100, 100)), png()[:200]]:
        with pytest.raises(RunError):
            generate(
                tmp_path, [*([ACCEPT] if not calls else []), SUCCESS, image_response(data)], calls
            )
    monkeypatch.setattr(pruna, "MAX_PNG", 8)
    with pytest.raises(RunError, match="size limit"):
        generate(tmp_path, [SUCCESS, image_response(png())], calls)
    assert not (tmp_path / "board.png").exists()
    assert sum(r.method == "POST" for r in calls) == 1


def test_unavailable_uploaded_edit_preserves_the_original_once(tmp_path):
    original = png()
    calls = []
    failure = {
        "status": "failed",
        "status_code": 500,
        "message": "Prediction failed",
        "error": "Input validation error: 500 Server Error: Internal Server Error for url: https://example.invalid/file",
        "moderation": None,
    }
    replies = [{"id": "input"}, ACCEPT, failure]

    def respond(request):
        assert request.url.host == "api.pruna.ai"
        calls.append(request.method)
        return httpx.Response(200, json=replies.pop(0))

    target = tmp_path / "image-edit"
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:

        def submit():
            return pruna.generate(
                client=client,
                key=KEY,
                prompt=PROMPT,
                quality="high",
                directory=target,
                original=original,
            )

        assert submit() == submit() == original
        assert calls == ["POST", "POST", "GET"]
        assert not (target / "board.png").exists()
        record = receipt(target)
        assert record["status"] == "failed"
        status = target / "status.json"
        for change in [
            {"moderation": "blocked"},
            {"id": "p-2"},
            {"status_code": 422},
            {"status": "processing"},
            {"error": "Policy violation"},
            {"output": "unknown"},
        ]:
            status.write_text(json.dumps({**failure, **change}), encoding="utf8")
            updated = dict(record, failure_sha256=pruna.digest(status.read_bytes()))
            assert not pruna._terminal_edit_failure(target, updated)
        with pytest.raises(RunError):
            submit()
        assert len(calls) == 3
