import base64
import io
import json

import httpx
import pytest
from PIL import Image, ImageDraw

from chalk.run import RunError
from chalk.vision import assign

KEY = "private-vision-key"
MODEL = "inkling-2-small"
OWNERS = {"g001": "s03-b01", "g002": "s03-b02", "g003": "s03-b02"}


@pytest.fixture
def scene(tmp_path):
    board = Image.new("RGB", (1536, 864), "white")
    draw = ImageDraw.Draw(board)
    boxes = [[112, 360, 230, 410], [390, 350, 409, 369], [490, 370, 509, 389]]
    for x1, y1, x2, y2 in boxes:
        draw.rectangle((x1, y1, x2 - 1, y2 - 1), fill="#123456")
    out = io.BytesIO()
    board.save(out, "PNG")
    return {
        "key": KEY,
        "directory": tmp_path / "vision",
        "board": out.getvalue(),
        "director": {
            "script": "The nozzle opens. Two droplets escape.",
            "beats": [
                {"id": "s03-b01", "phrase": "The nozzle opens.", "drawing": "Contradictory hint"},
                {"id": "s03-b02", "phrase": "Two droplets escape.", "position": "Invented hint"},
            ],
        },
        "candidates": [
            {
                "id": f"g{i:03d}",
                "box": box,
                "rgb": [18, 52, 86],
                "pixels": (box[2] - box[0]) * (box[3] - box[1]),
            }
            for i, box in enumerate(boxes, 1)
        ],
    }


def response(content=None, *, model=MODEL, finish="stop"):
    return {
        "model": model,
        "choices": [
            {
                "finish_reason": finish,
                "message": {"content": content if content is not None else json.dumps(OWNERS)},
            }
        ],
        "usage": {"prompt_tokens": 500, "completion_tokens": 40},
    }


def test_vision_request_binding_redaction_and_offline_replay(scene):
    calls = []
    directory = scene["directory"]
    reply = response()
    reply["choices"][0]["message"]["reasoning_content"] = "discard-me"

    def mock(request):
        calls.append(request)
        assert request.method == "POST"
        assert request.url == "https://api.cerebras.ai/v1/chat/completions"
        assert request.headers["Authorization"] == f"Bearer {KEY}"
        assert (directory / "request.json").read_bytes() == request.content
        assert json.loads((directory / "receipt.json").read_bytes())["status"] == "submitted"
        body = json.loads(request.content)
        assert body["model"] == MODEL
        assert not {"max_tokens", "max_completion_tokens"} & body.keys()
        structured = body["response_format"]["json_schema"]
        assert structured["strict"] is True
        schema = structured["schema"]
        assert schema["additionalProperties"] is False
        assert schema["$defs"]["beat"]["enum"] == ["s03-b01", "s03-b02"]
        assert set(schema["required"]) == OWNERS.keys() == schema["properties"].keys()
        data, image = body["messages"][1]["content"]
        assert (
            image["image_url"]["url"]
            == "data:image/png;base64," + base64.b64encode(scene["board"]).decode()
        )
        assert json.loads(data["text"])["candidates"] == scene["candidates"]
        assert "Two droplets escape." in data["text"]
        assert "Contradictory hint" not in data["text"] and "Invented hint" not in data["text"]
        return httpx.Response(200, json=reply)

    with httpx.Client(transport=httpx.MockTransport(mock)) as client:
        assert assign(client=client, **scene) == OWNERS
        assert assign(client=client, **{**scene, "key": ""}) == OWNERS
    assert len(calls) == 1
    assert json.loads((directory / "response.bin").read_bytes()) == response()
    assert json.loads((directory / "receipt.json").read_bytes())["status"] == "complete"
    for path in directory.iterdir():
        assert b"discard-me" not in path.read_bytes() and KEY.encode() not in path.read_bytes()


@pytest.mark.parametrize(
    "change", ["request.json", "receipt.json", "response.bin", "director", "box"]
)
def test_tampering_and_changed_inputs_cannot_cause_rebilling(scene, change):
    calls = []

    def mock(request):
        calls.append(request)
        return httpx.Response(200, json=response())

    with httpx.Client(transport=httpx.MockTransport(mock)) as client:
        assert assign(client=client, **scene) == OWNERS
        if change == "director":
            scene["director"]["beats"][0]["phrase"] = "The nozzle closes."
        elif change == "box":
            scene["candidates"][0]["box"][0] += 1
        else:
            (scene["directory"] / change).write_bytes(b"changed")
        with pytest.raises(RunError):
            assign(client=client, **scene)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "reply",
    [
        response('{"g001":"s03-b01","g001":"s03-b02","g002":"s03-b02","g003":"s03-b02"}'),
        response(json.dumps({**OWNERS, "g003": "unknown-beat"})),
        response(json.dumps({**OWNERS, "unknown": "s03-b01"})),
        response("{}"),
        response("not JSON"),
        response(finish="length"),
        response(model="unexpected"),
        response(KEY),
        {"error": "oops"},
        httpx.ReadTimeout("uncertain"),
        307,
        401,
        429,
        503,
    ],
)
def test_failed_or_incomplete_assignment_stays_claimed(scene, reply):
    calls = []

    def mock(request):
        calls.append(request)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, int):
            return httpx.Response(reply, headers={"location": "https://other.invalid/"})
        return httpx.Response(200, json=reply)

    with httpx.Client(transport=httpx.MockTransport(mock), follow_redirects=True) as client:
        for _ in range(2):
            with pytest.raises(RunError):
                assign(client=client, **scene)
    assert len(calls) == 1
    assert json.loads((scene["directory"] / "receipt.json").read_bytes())["status"] != "complete"
    assert all(KEY.encode() not in path.read_bytes() for path in scene["directory"].iterdir())


def test_nothing_to_resolve_or_unsafe_input_never_submits(scene):
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail())) as client:
        assert assign(client=client, **{**scene, "candidates": []}) == {}
        for args in [
            {"key": ""},
            {"key": "bad\r\nheader"},
            {"board": b"invalid"},
            {"director": {"beats": []}},
            {"candidates": scene["candidates"] * 2},
            {"candidates": [{"id": "outside", "box": [0, 0, 1537, 864]}]},
        ]:
            with pytest.raises(RunError):
                assign(client=client, **{**scene, **args})
    assert not scene["directory"].exists()
