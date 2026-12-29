"""The paid direction request determines how we interpret its paint inventory."""

import json
from copy import deepcopy

import httpx
import pytest

from chalk.models import CEREBRAS_ENDPOINT, apply_model
from chalk.paid import exchange
from chalk.storyboard import compact, inkling, planning, prompts
from chalk.storyboard.director import _Turn
from chalk.storyboard.planning import SceneDirection
from tests.test_compact_direction import _sample, _scripted

MODEL = "inkling-2-small"


@pytest.mark.parametrize(
    ("version", "description", "ink", "accept"),
    [
        (18, "Thin spaced field lines around two bodies.", "#2177D0", True),
        (18, "Straight diverging ray set grazing the edges.", "#F7C948", True),
        (17, "Thin spaced field lines around two bodies.", "#2177D0", False),
        (18, "Thin spaced field lines with a filled band.", "#2177D0", False),
        (18, "Two rays skimming a surface.", "#aaaaaa", False),
        (18, "A panel with spaced rays inside.", "#2177D0", False),
    ],
)
def test_white_space_inside_a_path_is_not_an_opaque_drawing(version, description, ink, accept):
    job, draft = _sample()
    graphics = draft["design"]["graphics"]
    graphics.append(
        dict(
            graphics[0],
            id="paths",
            beat_id="b3",
            description=description,
            internal_details=[],
            bounds=dict(x=52, y=200, width=852, height=445),
            fill_color=ink,
        )
    )
    expanded = inkling.expand_direction(draft, job)
    context = dict(expanded["scene"], pipeline_version=version)
    if accept:
        assert planning.check_design(expanded["design"], context)["graphics"][-1]["id"] == "paths"
    else:
        with pytest.raises(planning.PlanError, match="encloses multiple"):
            planning.check_design(expanded["design"], context)


def _scene():
    job, draft = _scripted()
    job["model"] = MODEL
    job["next_scene"] = {"id": "s02", "micro_idea": "Follow a second stone."}
    job["lesson_plan"]["outline"] = [
        dict(job["scene_plan"], source_ids=["c2"]),
        dict(job["next_scene"], handoff_question="Where does it land?"),
        {"id": "s03", "micro_idea": "Compare both landings."},
    ]
    return job, draft


def test_bound_projection_retains_cues_facts_and_the_layout_example():
    job, _ = _scene()
    payload = compact.teaching_task(job)
    before = deepcopy(payload)
    previous = prompts.sarvam_body("SceneDirection", payload)
    current = prompts.sarvam_body("SceneDirection", payload, inventory_model=MODEL)
    assert payload == before
    assert len(json.dumps(current)) < len(json.dumps(previous))
    sent = json.loads(current["messages"][-1]["content"])
    prior = json.loads(previous["messages"][-1]["content"])
    assert sent["static_worked_example"] == prior["static_worked_example"]
    assert sent["task"]["scene_plan"] == job["scene_plan"]
    assert sent["task"]["next_scene"] == job["next_scene"]
    rules = current["messages"][0]["content"]
    assert "strokes tracing the same route on one cue ONE graphic owner" in rules
    assert "never overlapping fans of lines" in rules
    assert sent["task"]["lesson_plan"]["outline"] == [
        {"id": "s01", "source_ids": ["c2"]},
        {"id": "s02", "handoff_question": "Where does it land?"},
        job["lesson_plan"]["outline"][2],
    ]
    wire = apply_model(current, MODEL)
    assert wire["reasoning_effort"] == "high"
    assert not {"max_tokens", "max_completion_tokens"} & wire.keys()
    schema = wire["response_format"]["json_schema"]["schema"]
    old = previous["response_format"]["json_schema"]["schema"]
    assert (
        schema["$defs"]["Moment"]
        == old["properties"]["scene"]["properties"]["moments"]["properties"]["b1"]
    )
    for key in ("connectors", "graphics", "labels"):
        definition = schema["properties"]["design"]["properties"][key]["items"]["properties"]
        original = old["properties"]["design"]["properties"][key]["items"]["properties"]
        assert definition["bounds"] == {"$ref": "#/$defs/Bounds"}
        assert schema["$defs"]["Bounds"] == original["bounds"]
        assert definition["beat_id"]["enum"] == ["b1", "b2", "b3"]
    assert prompts.sarvam_body("SceneDirection", payload) == previous


@pytest.mark.parametrize("model,unbound", [("sarvam-105b", False), (MODEL, True)])
def test_unbound_or_other_model_keeps_the_original_schema(model, unbound):
    job, _ = _scene()
    if unbound:
        job["validation_feedback"] = "Correct a factual error in the speech."
    task = compact.teaching_task(job)
    prior = prompts.sarvam_body("SceneDirection", task)
    request = prompts.sarvam_body("SceneDirection", task, inventory_model=model)
    assert request["response_format"] == prior["response_format"]
    assert request["messages"][1] == prior["messages"][1]


@pytest.mark.parametrize("profile", ["compact", "inventory", "routes", "strokes", "guided_strokes"])
def test_heading_repair_follows_paid_projection_and_replays_without_spending(tmp_path, profile):
    job, draft = _scene()
    draft["scene"].pop("hold_beat_id", None)
    labels = draft["design"]["labels"]
    title = job["scene_plan"]["title"]
    labels.append(dict(labels[0], id="echo", text=title.lower(), relative_size="label"))
    sent = []

    def answer(req):
        sent.append(json.loads(req.content))
        message = {"role": "assistant", "content": json.dumps(draft)}
        return httpx.Response(
            200, json={"choices": [{"finish_reason": "stop", "message": message}]}
        )

    path = tmp_path / "direction"
    key = "offline-inventory-turn"
    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        if profile != "guided_strokes":
            stage, payload = _Turn(job, "high").prepare()
            intent = prompts.sarvam_body(
                stage,
                payload,
                inventory_model=MODEL if profile != "compact" else None,
                prior_inventory=profile == "inventory",
                stroke_layout=profile == "strokes",
            )
            body = apply_model(intent, MODEL, guided=True)
            exchange(path, key=key, url=CEREBRAS_ENDPOINT, client=client, body=body)
        for _ in range(2):
            turn = _Turn(job, "high")
            stage, payload = turn.prepare(recorded=path / "request.json")
            raw, stream = turn._chat(client, key, path, stage, payload)
            assert turn.profile == profile.removeprefix("guided_")
            entry = turn._answer(raw, stream, path, stage, payload)
            scene = SceneDirection.model_validate(entry)
            assert scene.scene.narration == " ".join(job["scene_plan"]["spoken_steps"])
            assert scene.scene.hold_beat_id == ""
            assert [text.text for text in scene.design.texts] == (
                [title, "Gravity", title.lower()] if profile == "compact" else [title, "Gravity"]
            )
    assert len(sent) == 1
    rules = sent[0]["messages"][0]["content"]
    assert ("distinct saturated ink" in rules) == profile.endswith("strokes")
    assert (f"up to {planning.MAX_PAINTED_WORDS} words" in rules) == (profile == "guided_strokes")
    assert sent[0]["reasoning_effort"] == "high"
    assert bool(sent[0]["response_format"]["json_schema"]["schema"].get("$defs")) == (
        profile != "compact"
    )


def test_artist_style_phrase_cannot_excuse_real_leakage_or_a_style_only_answer():
    job, draft = _scene()
    style = "lively black marker contours, restrained flat accent fills"
    design = draft["design"]
    design["composition"] = f"The stone is falling below the ledge. Use {style} on white."
    # The previous profile bought a correction. Existing receipts must still replay it.
    assert prompts.copied_example({"design": design}, job)
    assert not prompts.copied_example({"design": design}, job, route_profile=True)
    for text in (
        style,
        f"The stone is drawn with {style}, ample breathing room.",
        f"A stone drawn with {style}. Route paths through open lanes between endpoints, "
        "never across another cue.",
        "A bundle of rays or paths must never wrap around objects from earlier cues.",
    ):
        assert prompts.copied_example(
            {"design": dict(design, composition=text)}, job, route_profile=True
        )
    assert prompts.copied_example(
        {"scene": {"narration": design["composition"]}}, job, route_profile=True
    )
    design["graphics"][0]["description"] = design["composition"]
    assert prompts.copied_example({"design": design}, job, route_profile=True)
