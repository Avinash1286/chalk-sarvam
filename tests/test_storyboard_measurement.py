"""Measure and patch only the exact board named by the private receipt."""

import base64
import json
from copy import deepcopy
from io import BytesIO

import httpx
import pytest
from PIL import Image

from chalk import pruna
from chalk.animation.annotation import selector_context
from chalk.paid import digest
from chalk.run import RunError
from chalk.sarvam import ENDPOINT
from chalk.storyboard import measurement, prompts
from chalk.storyboard.artwork import edit_prompt
from chalk.storyboard.core import CuedAnnotation
from chalk.storyboard.measurement import SelectorTurn, measure


def _png(color):
    out = BytesIO()
    Image.new("RGB", pruna.SIZE, color).save(out, "PNG")
    return out.getvalue()


PNG = _png("white")
RESTORED = _png("ivory")
KEY = "sarvam-private-vision"
P_KEY = "pruna-private-images"


def geometry(x, width):
    return dict(boxes=[dict(x=x, y=120, width=width, height=350)], polygons=[], pixel_mode="all")


@pytest.fixture
def payload():
    return {
        "design": {
            "texts": [{"id": "label", "text": "Ice"}],
            "graphics": [{"id": "cube"}, {"id": "glass"}],
        },
        "source_ink_geometry": {"components": [{"bounds": [60, 125, 760, 330]}]},
        "renderer_ink_bands": [{"y": [118, 463], "x_spans": [[54, 826]]}],
        "validation_feedback": "Selectors share ink at a contour.",
        "ownership_diagnostics": {
            "overlaps": [{"ids": ["cube", "glass"], "bounds": [390, 150, 412, 200]}]
        },
        "previous_annotation": {
            "artwork_ok": True,
            "artwork_issues": [],
            "regions": [
                dict(
                    id="label",
                    kind="text",
                    description="Name",
                    observed_text="Ice",
                    **geometry(830, 165),
                ),
                dict(
                    id="glass",
                    kind="graphic",
                    description="Rim",
                    observed_text="",
                    **geometry(390, 430),
                ),
                dict(
                    id="cube",
                    kind="graphic",
                    description="Blue cube",
                    observed_text="",
                    **geometry(55, 360),
                ),
            ],
        },
        "correction_ids": ["cube", "glass"],
    }


@pytest.fixture
def patch():
    return {
        "artwork_ok": True,
        "artwork_issues": [],
        "regions": {"cube": geometry(55, 345), "glass": geometry(400, 420)},
    }


def test_compact_selector_preserves_pixels_observed_spelling_and_review(payload):
    design = payload["design"]
    design["texts"][0]["text"] = "बर्फ"
    context = selector_context({"illustration_version": 9}, design)
    turn = SelectorTurn(context, correction=False)
    body = turn.body(PNG, language="hi-IN")
    assert (
        base64.b64decode(body["messages"][1]["content"][1]["image_url"]["url"].split(",")[1]) == PNG
    )
    fields = body["response_format"]["json_schema"]["schema"]["properties"]["regions"]
    assert fields["required"] == ["cube", "glass", "label"]
    assert fields["properties"]["cube"]["required"] == ["boxes", "polygons"]
    assert "observed_text" in fields["properties"]["label"]["required"]
    assert "minified" in body["messages"][0]["content"]
    data = {
        "artwork_ok": False,
        "artwork_issues": ["ARTWORK: label misspelled"],
        "regions": {
            "label": dict(
                boxes=[[830, 120, 165, 350]], polygons=[], observed_text="बरफ", pixel_mode="dark"
            ),
            "glass": dict(boxes=[], polygons=[[405, 100, 410, 220, 540, 140]]),
            "cube": dict(boxes=[[55, 120, 345.5, 350]], polygons=[]),
        },
    }
    frozen = deepcopy(data)
    expanded = turn.validate(data)
    cube, glass, label = expanded["regions"]
    assert data == frozen and not expanded["artwork_ok"]
    assert expanded["artwork_issues"] == data["artwork_issues"]
    assert cube["boxes"] == geometry(55, 345.5)["boxes"] and cube["pixel_mode"] == "all"
    assert glass["polygons"] == data["regions"]["glass"]["polygons"]
    assert label["observed_text"] == "बरफ" and label["pixel_mode"] == "dark"
    assert "geometry_format" not in selector_context({"illustration_version": 8}, design)


@pytest.mark.parametrize("bad", ["omit", "invent", "short", "fabricate", "negative"])
def test_compact_measurement_rejects_incomplete_or_untrusted_fields(payload, bad):
    turn = SelectorTurn(
        selector_context({"illustration_version": 9}, payload["design"]), correction=False
    )
    regions = {k: dict(boxes=[[10, 20, 30, 40]], polygons=[]) for k in ("cube", "glass", "label")}
    regions["label"].update(observed_text="Ice", pixel_mode="all")
    if bad == "omit":
        del regions["label"]["observed_text"]
    elif bad == "invent":
        regions["unknown"] = regions.pop("glass")
    elif bad == "short":
        regions["cube"]["boxes"][0].pop()
    elif bad == "fabricate":
        regions["cube"]["description"] = "untrusted"
    else:
        regions["cube"]["boxes"][0][2] = -1
    with pytest.raises(ValueError):
        turn.validate(dict(artwork_ok=True, artwork_issues=[], regions=regions))


def test_duplicate_hints_retain_visual_review_and_exact_destination(payload):
    design = payload["design"]
    design["graphics"][0]["arrow_route"] = "toward the glass"
    lines = [{"candidate": "label", "bounds": [10, top, 20, 10]} for top in (345, 570)]
    for version in (9, 10):
        task = selector_context({"illustration_version": version}, design)
        task.update(caption_landmarks={"measured_lines": lines}, source_ink_geometry={})
        body = SelectorTurn(task, correction=False).body(PNG)
        prompt = body["messages"][1]["content"][0]["text"]
        assert ("Several line locations match label" in prompt) is (version == 10)
        assert ("toward the glass" in prompt) is (version == 10)
        assert ("visible tip" in prompt) is (version == 10)


def test_keyed_version_still_scopes_patches_to_disputed_ids(payload, patch):
    turn = SelectorTurn({**payload, "geometry_format": "keyed-v1"}, correction=True)
    assert turn.stage == "SelectorPatch"
    assert turn.validate(patch)["regions"][0] == payload["previous_annotation"]["regions"][0]


def test_scoped_schema_complete_context_and_ordered_merge(payload, patch):
    original = deepcopy(payload)
    turn = SelectorTurn(payload, correction=True)
    body = turn.body(PNG)
    assert body["reasoning_effort"] == "low" and body["model"] == "gemma4"
    assert turn.stage == "SelectorPatch"
    system, user = (m["content"] for m in body["messages"])
    assert "Worked example" in system and "only the correction_ids" in system
    assert "Return one region for each inventory ID" not in system
    assert json.loads(user[0]["text"])["task"] == payload
    assert base64.b64decode(user[1]["image_url"]["url"].split(",")[1]) == PNG
    spec = body["response_format"]["json_schema"]
    assert spec["strict"] and spec["name"] == turn.stage
    schema = spec["schema"]
    fields = schema["properties"]["regions"]
    assert fields["required"] == ["cube", "glass"] and not fields["additionalProperties"]
    assert set(fields["properties"]["glass"]["properties"]) == {"boxes", "polygons", "pixel_mode"}
    merged = turn.validate(patch)
    before = payload["previous_annotation"]["regions"]
    expected = [
        before[0],
        {**before[1], **patch["regions"]["glass"]},
        {**before[2], **patch["regions"]["cube"]},
    ]
    assert merged["regions"] == expected
    assert CuedAnnotation.model_validate(merged).model_dump() == merged
    assert payload == original


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p.update(correction_ids=[]),
        lambda p: p.update(correction_ids=["cube", "cube"]),
        lambda p: p.update(correction_ids=["glass", "cube", "label"]),
        lambda p: p.update(correction_ids=["unknown"]),
        lambda p: p.update(restored_ids=["label"]),
        lambda p: p["previous_annotation"].update(artwork_ok=False),
        lambda p: p["previous_annotation"].update(artwork_issues=["OWNERSHIP: unclear"]),
        lambda p: p["previous_annotation"]["regions"][0].update(observed_text="Ic"),
        lambda p: p["previous_annotation"]["regions"][1].update(id="cube"),
        lambda p: p["previous_annotation"]["regions"][1].update(kind="text"),
        lambda p: p["previous_annotation"]["regions"].pop(),
    ],
)
def test_artwork_ambiguity_and_invalid_scope_get_full_review(payload, mutation):
    mutation(payload)
    turn = SelectorTurn(payload, correction=True)
    body = turn.body(PNG)
    assert body["reasoning_effort"] == "high"
    assert turn.stage == "Annotation"
    assert "correction_ids" not in turn.payload
    assert "exactly 3 regions" in body["messages"][1]["content"][0]["text"]


def test_initial_selector_unchanged(payload):
    prior = {k: v for k, v in payload.items() if k in {"design", "source_ink_geometry"}}
    turn = SelectorTurn(prior, correction=False)
    assert turn.body(PNG) == prompts.sarvam_body("Annotation", prior, png=PNG)


@pytest.mark.parametrize("unmatched", [True, False])
def test_initial_selector_matches_internal_ink_and_ocr_evidence(payload, unmatched):
    task = {
        "design": payload["design"],
        "source_ink_geometry": payload["source_ink_geometry"],
        "cue_groups": {"glass": "first", "cube": "second"},
        "interior_landmarks": {
            "fills": [[100, 215, 51, 70, "#aabbcc"]],
            "strokes": [[101, 215, 48, 5]],
        },
        "caption_landmarks": {"unmatched_lines": [{"text": "Icc"}] if unmatched else []},
    }
    body = SelectorTurn(task, correction=False).body(PNG)
    sent = json.loads(body["messages"][1]["content"][0]["text"])["task"]
    guidance = sent.pop("measurement_guidance")
    assert sent == task
    assert "cue_groups" in guidance and "interior_landmarks" in guidance
    assert "strokes" in guidance and "underlying object" in guidance
    assert ("unmatched_lines" in guidance) == unmatched


@pytest.mark.parametrize(
    "mutation",
    [
        lambda r: r.pop("glass"),
        lambda r: r.update(label=geometry(500, 50)),
        lambda r: r["cube"].update(id="label"),
        lambda r: r["cube"].update(observed_text="X"),
        lambda r: r["cube"].pop("polygons"),
        lambda r: r["cube"].update(pixel_mode="dark"),
        lambda r: r["cube"].update(boxes=[]),
        lambda r: r["cube"].update(polygons=[[1, 2, 3, 4, 5]]),
        lambda r: r["cube"].update(**geometry(975, 35)),
        lambda r: r["cube"].update(**geometry(0, "35")),
    ],
)
def test_invalid_patch_cannot_rewrite_other_regions(payload, patch, mutation):
    original = deepcopy(payload)
    turn = SelectorTurn(payload, correction=True)
    mutation(patch["regions"])
    with pytest.raises(ValueError):
        turn.validate(patch)
    assert payload == original


@pytest.fixture
def scene(tmp_path, payload):
    path = tmp_path / "s01"
    (path / "image-original").mkdir(parents=True)
    (path / "image-original" / "board.png").write_bytes(PNG)
    design = deepcopy(payload["design"])
    for region in design["graphics"] + design["texts"]:
        region.update(bounds=geometry(100, 120)["boxes"][0], kind="illustration")
    (path / "board.json").write_text(json.dumps({"scene": {"id": "s01"}, "design": design}))
    return path


def _response(value):
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": json.dumps(value)}, "finish_reason": "stop"}]},
    )


def _inspect(monkeypatch, payload, second):
    def inspect(board, source, *, annotation=None, revision=0, artwork_feedback=None):
        if revision:
            assert annotation is None and artwork_feedback["source_sha256"] == digest(PNG)
            return {
                "outcome": "needs_selector",
                "selector_input": {"design": payload["design"], "restored_ids": ["label"]},
            }
        if annotation is not None:
            return second
        return {"outcome": "needs_selector", "selector_input": {"design": payload["design"]}}

    monkeypatch.setattr(measurement, "_inspect", inspect)


def _run(scene, handler):
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return measure(client, KEY, scene, quality="high", pruna_key=P_KEY, language="hi-IN")


def _offline(request):
    pytest.fail("No request is allowed for an accepted measurement.")


def _input(request, image):
    assert str(request.url) == ENDPOINT
    assert request.headers["api-subscription-key"] == KEY and "apikey" not in request.headers
    body = json.loads(request.content)
    assert body["model"] == "gemma4"
    text, url = body["messages"][1]["content"]
    assert base64.b64decode(url["image_url"]["url"].split(",")[1]) == image
    return json.loads(text["text"])


def test_local_does_not_spend(scene, monkeypatch):
    monkeypatch.setattr(measurement, "_inspect", lambda *a: {"outcome": "ok"})
    state = _run(scene, _offline)
    assert not state["annotation"] and state["selector_turns"] == 0
    assert (scene / "image/board.png").read_bytes() == PNG
    assert _run(scene, _offline) == state


@pytest.mark.parametrize(
    "final", ["ok", "complete_length", "truncated", "outside_scope", "duplicate", "refused"]
)
def test_replay_uses_only_valid_same_source_geometry(scene, payload, patch, monkeypatch, final):
    _inspect(monkeypatch, payload, {"outcome": "needs_selector", "selector_input": payload})
    calls = []

    def provider(request):
        text = _input(request, PNG)
        calls.append(text["stage"])
        if len(calls) == 1:
            return _response(payload["previous_annotation"])
        if final == "outside_scope":
            patch["regions"].pop("cube")
        msg = {"content": json.dumps(patch)}
        if final == "duplicate":
            msg["content"] = msg["content"].replace('"cube":', '"cube": {}, "cube":')
        if final == "refused":
            msg["refusal"] = "Denied"
        if final == "truncated":
            msg["content"] = msg["content"][:-1]
        reason = "length" if final in {"complete_length", "truncated"} else "stop"
        return httpx.Response(
            200,
            json={"choices": [{"message": msg, "finish_reason": reason}]},
        )

    if final == "refused":
        with pytest.raises(RunError, match="declined"):
            _run(scene, provider)
        assert not (scene / "selectors.json").exists()
        return
    state = _run(scene, provider)
    assert calls == ["Annotation", "SelectorPatch"]
    assert state["selector_turns"] == 2
    expected = (
        SelectorTurn(payload, correction=True).validate(patch)
        if final in {"ok", "complete_length"}
        else payload["previous_annotation"]
    )
    assert state["annotation"] == expected
    assert _run(scene, _offline) == state
    (scene / "selectors.json").unlink()
    assert _run(scene, _offline) == state
    (scene / "image/board.png").write_bytes(RESTORED)
    with pytest.raises(RunError, match="changed"):
        _run(scene, _offline)


def test_bad_first_turn_has_no_verified_scope(scene, payload, monkeypatch):
    _inspect(monkeypatch, payload, {})
    calls = []

    def provider(request):
        text = _input(request, PNG)
        assert text["stage"] == "Annotation"
        calls.append(text)
        assert "correction_ids" not in text["task"]
        return _response({"regions": []})

    state = _run(scene, provider)
    assert len(calls) == 2 and calls[1]["task"]["validation_feedback"]
    assert state["annotation"] is None and state["artwork_feedback"] is None
    assert (scene / "image/board.png").read_bytes() == PNG


@pytest.mark.parametrize("status", [None, 408, 429, 500, 502, 503, 504])
def test_unavailable_measurement_uses_local_recovery_without_retry(
    scene, payload, monkeypatch, status
):
    _inspect(monkeypatch, payload, {})
    calls = []

    def provider(request):
        calls.append(request.url)
        if status is None:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(status)

    result = _run(scene, provider)
    assert result["selector_unavailable"] and result["annotation"] is None
    assert len(calls) == 1 and not (scene / "select-correction").exists()
    assert (scene / "image/board.png").read_bytes() == PNG
    (scene / "selectors.json").unlink()
    assert _run(scene, _offline) == result
    (scene / "selectors.json").unlink()
    (scene / "select/request.json").write_bytes(b"{}")
    with pytest.raises(RunError, match="Unsettled"):
        _run(scene, _offline)


@pytest.mark.parametrize("lost", [httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError])
@pytest.mark.parametrize("correction", [False, True])
def test_interrupted_measurement_after_headers_preserves_prior_geometry(
    scene, payload, monkeypatch, lost, correction
):
    _inspect(monkeypatch, payload, {"outcome": "needs_selector", "selector_input": payload})
    calls = []

    class Disconnected(httpx.SyncByteStream):
        def __iter__(self):
            yield b'{"choices":['
            raise lost("interrupted")

    def provider(request):
        calls.append(_input(request, PNG)["stage"])
        if correction and len(calls) == 1:
            return _response(payload["previous_annotation"])
        return httpx.Response(200, stream=Disconnected())

    result = _run(scene, provider)
    assert calls == (["Annotation", "SelectorPatch"] if correction else ["Annotation"])
    assert result["selector_unavailable"]
    assert result["annotation"] == (payload["previous_annotation"] if correction else None)
    assert (scene / "image/board.png").read_bytes() == PNG
    interrupted = scene / ("select-correction" if correction else "select")
    receipt = json.loads((interrupted / "receipt.json").read_bytes())
    assert receipt["http_status"] == 200 and receipt["status"] == "unknown"
    assert not (interrupted / "response.bin").exists()
    (scene / "selectors.json").unlink()
    assert _run(scene, _offline) == result


def test_unsafe_measurement_is_not_an_interrupted_read(scene, payload, monkeypatch):
    _inspect(monkeypatch, payload, {})
    with pytest.raises(RunError, match="safely store"):
        _run(scene, lambda request: httpx.Response(200, content=KEY.encode()))
    assert not (scene / "selectors.json").exists()
    with pytest.raises(RunError, match="Unsettled"):
        _run(scene, _offline)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
def test_bad_settings_are_never_masked(scene, payload, monkeypatch, status):
    _inspect(monkeypatch, payload, {})
    with pytest.raises(RunError, match=f"HTTP {status}"):
        _run(scene, lambda request: httpx.Response(status))
    assert not (scene / "selectors.json").exists()
    with pytest.raises(RunError, match="Unsettled"):
        _run(scene, _offline)


def test_lost_correction_keeps_verified_measurement(scene, payload, monkeypatch):
    _inspect(monkeypatch, payload, {"outcome": "needs_selector", "selector_input": payload})

    def provider(request):
        assert request.extensions["timeout"]["read"] == 90
        assert request.extensions["timeout"]["connect"] == 8
        if _input(request, PNG)["stage"] == "Annotation":
            return _response(payload["previous_annotation"])
        raise httpx.ReadTimeout("timeout")

    result = _run(scene, provider)
    assert result["selector_unavailable"]
    assert result["annotation"] == payload["previous_annotation"]
    assert result["selector_turns"] == 2


@pytest.mark.parametrize("outcome", ["edited", "failed", "rejected", "unsafe", "timeout"])
def test_edit_preserves_immutable_source_and_rechecks_only_new_geometry(
    scene, payload, monkeypatch, outcome
):
    feedback = {
        "source_sha256": digest(PNG),
        "findings": [{"element_id": "label", "observed": "missing caption", "expected": "Ice"}],
    }
    _inspect(monkeypatch, payload, {"outcome": "needs_correction", "artwork_feedback": feedback})
    board = json.loads((scene / "board.json").read_bytes())
    with pytest.raises(ValueError, match="evidence"):
        edit_prompt(board, feedback, RESTORED)
    calls = []

    def provider(request):
        url = str(request.url)
        calls.append(url)
        if url == ENDPOINT:
            task = _input(request, PNG if len(calls) == 1 else RESTORED)["task"]
            annotation = deepcopy(payload["previous_annotation"])
            if len(calls) > 1:
                assert task["restored_ids"] == ["label"]
                assert "previous_annotation" not in task
                annotation["regions"][0]["description"] = "Restored label"
            return _response(annotation)
        assert request.headers["apikey"] == P_KEY and "api-subscription-key" not in request.headers
        if url == "https://api.pruna.ai/v1/files":
            assert b'name="content"' in request.content and PNG in request.content
            if outcome == "timeout":
                raise httpx.ReadTimeout("timeout")
            return httpx.Response(
                201, json={"id": "http://wrong" if outcome == "unsafe" else "file-123.png"}
            )
        if url == pruna.ENDPOINT:
            data = json.loads(request.content)["input"]
            assert data["images"] == ["https://api.pruna.ai/v1/files/file-123.png"]
            assert data["prompt"] == edit_prompt(board, feedback, PNG).decode()
            assert data["mode"] == "quality" and data["prompt_upsampling"] is True
            return httpx.Response(201, json={"id": "p1"})
        if url.endswith("/status/p1"):
            if outcome == "failed":
                return httpx.Response(200, json={"id": "p1", "status": "failed"})
            if outcome == "rejected":
                return httpx.Response(
                    200, json={"id": "p1", "status": "failed", "reason": "rejected"}
                )
            return httpx.Response(
                200,
                json={
                    "id": "p1",
                    "status": "succeeded",
                    "output": "/v1/predictions/delivery/p1.png",
                },
            )
        assert url.endswith("/delivery/p1.png")
        return httpx.Response(200, headers={"Content-Type": "image/png"}, content=RESTORED)

    if outcome in {"unsafe", "timeout", "rejected"}:
        with pytest.raises(RunError):
            _run(scene, provider)
        with pytest.raises(RunError):
            _run(scene, _offline)
        assert not (scene / "image/board.png").exists()
        return
    state = _run(scene, provider)
    assert (scene / "image-original/board.png").read_bytes() == PNG
    expected = RESTORED if outcome == "edited" else PNG
    assert (scene / "image/board.png").read_bytes() == expected
    assert state["source_sha256"] == digest(expected)
    assert state["selector_turns"] == calls.count(ENDPOINT) == (2 if outcome == "edited" else 1)
    assert calls.count(pruna.ENDPOINT) == 1
    if outcome == "edited":
        assert state["annotation"]["regions"][0]["description"] == "Restored label"
        assert state["artwork_feedback"] == feedback
    else:
        assert state["annotation"] == payload["previous_annotation"]
    (scene / "selectors.json").unlink()
    assert _run(scene, _offline) == state


def test_new_delivery_normalizes_alpha_without_repainting_or_rewriting_old_receipts():
    png = BytesIO()
    Image.new("RGBA", pruna.SIZE, (31, 48, 255, 32)).save(png, "PNG")
    raw = png.getvalue()

    def respond(request):
        return httpx.Response(200, content=raw, headers={"Content-Type": "image/png"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        opaque = pruna._download(client, {"apikey": P_KEY}, pruna.ENDPOINT + "/delivery/a.png")
    assert pruna._verify_png(raw) == raw
    with Image.open(BytesIO(opaque)) as image:
        assert image.mode == "RGB" and image.size == pruna.SIZE
        assert image.getpixel((100, 100)) == (31, 48, 255)


@pytest.mark.parametrize("fixed", [True, False])
def test_measured_proportion_uses_one_edit_and_maps_only_replacement(
    scene, payload, monkeypatch, fixed
):
    from chalk.animation import area_evidence

    path = scene / "board.json"
    board = json.loads(path.read_bytes())
    board["scene"]["illustration_version"] = 4
    path.write_text(json.dumps(board))
    row = dict(
        element_id="cube",
        measured=0.25,
        expected=0.5,
        instruction="Fill the upper portion up to the central line.",
    )
    calls = []

    def verify(path, design):
        assert path.name == "board.png"
        return [row] if not fixed or path.read_bytes() == PNG else []

    def edit(**kwargs):
        assert kwargs["original"] == PNG
        assert row["instruction"] in kwargs["prompt"]
        assert kwargs["directory"] == scene / "image-edit"
        calls.append("edit")
        kwargs["directory"].mkdir()
        (kwargs["directory"] / "board.png").write_bytes(RESTORED)
        return RESTORED

    def inspect(board, path, **kwargs):
        assert path.read_bytes() == RESTORED and kwargs["revision"] == 1
        assert kwargs["artwork_feedback"]["findings"][0]["area_fraction"] == {
            "observed": 0.25,
            "expected": 0.5,
        }
        return dict(outcome="needs_selector", selector_input={"restored_ids": ["cube"]})

    def select(client, key, directory, turn, png, language):
        assert png == RESTORED and turn.payload["restored_ids"] == ["cube"]
        calls.append("measure")
        return payload["previous_annotation"], None

    monkeypatch.setattr(area_evidence, "area_findings", verify)
    monkeypatch.setattr(pruna, "generate", edit)
    monkeypatch.setattr(measurement, "_inspect", inspect)
    monkeypatch.setattr(measurement, "_select", select)
    with httpx.Client(transport=httpx.MockTransport(_offline)) as client:
        result = measure(client, KEY, scene, quality="high", pruna_key=P_KEY)
        assert result == measure(client, KEY, scene, quality="high", pruna_key=P_KEY)
    assert bool(result.get("area_discrepancies")) is not fixed
    assert calls == ["edit", "measure"]
    assert result["selector_turns"] == 1 and result["source_sha256"] == digest(RESTORED)
    assert (scene / "image-original" / "board.png").read_bytes() == PNG


def test_resume_keeps_existing_selector_branch(scene, monkeypatch):
    from chalk.animation import area_evidence

    original = scene / "image-original" / "board.png"
    board = json.loads((scene / "board.json").read_bytes())
    board["scene"]["illustration_version"] = 4
    (scene / "select").mkdir()
    (scene / "select" / "request.json").write_text("{}")
    monkeypatch.setattr(area_evidence, "area_findings", lambda *args: pytest.fail("intent changed"))
    monkeypatch.setattr(measurement, "_inspect", lambda *args: {"outcome": "needs_selector"})
    assert measurement._first_review(board, original, PNG)["outcome"] == "needs_selector"


def test_relationship_repairs_resolve_label_ids_to_lettering_never_locations(scene):
    board = json.loads((scene / "board.json").read_bytes())
    art = board["design"]
    art["texts"][0].update(id="l_oxygen", text="oxygen")
    art["graphics"][0].update(
        kind="illustration", description="A thin open tube", fill_color="#eeeeee"
    )
    key = art["graphics"][0]["id"]
    feedback = {
        "source_sha256": digest(PNG),
        "findings": [
            {
                "element_id": key,
                "observed": f"wrong relationship {key}, observed label 'stored food', required label 'l_oxygen'.",
                "expected": "A continuous drawing.",
            }
        ],
    }
    prompt = json.loads(edit_prompt(board, feedback, PNG))
    assert "required label 'oxygen'" in prompt["changes"]
    assert "l_oxygen" not in prompt["changes"]
    assert prompt["allowed_text"] == [t["text"] for t in art["texts"]]
    previous = json.loads(edit_prompt(board, feedback, PNG, prior=True))
    assert "allowed_text" not in previous and "required label 'oxygen'" not in previous["changes"]
