"""The painter receives the visible scene, distinct from the director's lesson context."""

import json

import httpx
import pytest

from chalk.direction import Direction, _compile, _request, direct
from chalk.lesson import LessonRequest
from chalk.paid import exchange
from chalk.planning import director_inputs, normalize_plan
from chalk.run import RunError
from chalk.sarvam import ENDPOINT
from tests.test_direction import KEY, offline, reply


@pytest.fixture
def scenes(orbit):
    req = LessonRequest(topic="How does a neural network recognize a leaf?", seconds=60)
    orbit["hook_object"] = "A green maple leaf with pointed lobes"
    orbit["lesson_arc"]["running_example"] = "Recognize a maple leaf by its outline."
    orbit["visual_conventions"] = ["The same green leaf with stem down."]
    orbit["scenes"][0].update(
        title="One clue",
        micro_idea="A pointed edge helps identify a leaf.",
        opens_on="One maple leaf",
        visual_topology="Whole leaf on left, enlarged pointed lobe on right.",
    )
    jobs = director_inputs(normalize_plan(orbit, req), req)
    for job in jobs:
        job["phrases"] = ["Look at the leaf.", "Notice its pointed edge."]
    return jobs


def test_same_subject_and_a_different_teaching_task_at_each_cut(scenes):
    tasks = []
    for job in scenes:
        system, message = _request(job, None)["messages"]
        tasks.append(system["content"])
        content = json.loads(message["content"])
        assert content["learner"] == job["lesson_plan"]["lesson_arc"]["learner_level"]
        assert content["running_example"] == "Recognize a maple leaf by its outline."
        assert content["hook_object"] == "A green maple leaf with pointed lobes"
        assert content["layout_guide"] == job["scene_plan"]["visual_topology"]
        assert content["role"] == job["scene_plan"]["story_role"]
        assert "physical_reference" not in content
        assert ("previous_layout" in content) == (not job["is_opening"])
        assert "Only spoken_phrases supply visible content" in system["content"]
    assert len(set(tasks)) == 3


def test_repeated_outline_uses_new_spoken_example_without_a_second_plan(scenes):
    first, middle, _ = scenes
    current = middle["scene_plan"]
    for key in ("micro_idea", "visual_topology"):
        current[key] = first["scene_plan"][key]
    middle["phrases"] = ["Turn to its outline.", "The sharp tips form a pattern."]
    fresh = json.loads(_request(middle, None)["messages"][1]["content"])
    previous = json.loads(_request(middle, None, archived=True)["messages"][1]["content"])
    assert fresh["teaching_point"] == middle["phrases"][-1]
    assert fresh["previous_layout"] == current["visual_topology"]
    assert fresh["layout_guide"] != fresh["previous_layout"]
    assert previous["teaching_point"] == current["micro_idea"]


def draft():
    return {
        "composition": "A maple leaf at left, enlarged lobe at right.",
        "beats": {
            "ink_1": {
                "position": "left",
                "drawing": "Green maple leaf with a short label below it.",
                "labels": [{"text": "Unknown symbol", "position": "left"}],
            },
            "ink_2": {
                "position": "right of ink_1",
                "drawing": "Green pointed lobe in close-up, labeled 'Input'.",
                "labels": [{"text": "pointed edge", "position": "below the lobe"}],
            },
        },
    }


def test_painter_receives_visible_detail_and_no_future_operations(tmp_path, scenes):
    job = scenes[0]
    data = draft()
    with httpx.Client(transport=httpx.MockTransport(lambda _: reply(**data))) as client:
        director, prompt = direct(client=client, key=KEY, job=job, directory=tmp_path)
    board = json.loads(prompt)
    assert director["beats"][1]["drawing"] == data["beats"]["ink_2"]["drawing"]
    assert [b["phrase"] for b in director["beats"]] == job["phrases"]
    assert board["allowed_text"] == ["One clue", "pointed edge"]
    assert board["features"][0]["labels"] == []
    assert board["features"][0]["drawing"] == "Green maple leaf."
    assert board["features"][1]["drawing"] == "Green pointed lobe in close-up."
    assert board["features"][1]["labels"] == data["beats"]["ink_2"]["labels"]
    for unspoken in ("Unknown symbol", "Input", "ink_1", "geometry", "scores", "digit"):
        assert unspoken not in prompt
    assert "arrow" not in prompt
    assert "equal margins" in board["lettering"]


def test_new_rules_do_not_rewrite_a_paid_direction(tmp_path, scenes):
    job = scenes[0]
    data = draft()
    old_request = _request(job, None, archived=True)
    old_draft = Direction(
        composition=data["composition"],
        teaching_point=job["scene_plan"]["micro_idea"],
        beats=list(data["beats"].values()),
    )
    prior = _compile(job, old_draft, archived=True)
    assert len(_compile(job, old_draft)[1]) < len(prior[1])
    with httpx.Client(transport=httpx.MockTransport(lambda _: reply(**data))) as client:
        exchange(tmp_path / "direction", client=client, key=KEY, url=ENDPOINT, body=old_request)
    with httpx.Client(transport=httpx.MockTransport(offline)) as client:
        assert direct(client=client, key=KEY, job=job, directory=tmp_path) == prior
        job["phrases"][1] = "Count the lobes."
        with pytest.raises(RunError, match="changed or corrupt"):
            direct(client=client, key=KEY, job=job, directory=tmp_path)


def _copied_field(field):
    data = draft()
    if field == "composition":
        data[field] = (
            "One short sentence locating and counting the main subjects below the heading."
        )
    elif field == "drawing":
        data["beats"]["ink_1"][field] = "A short literal description of ONLY the pointed leaf."
    else:
        data["beats"]["ink_2"]["drawing"] = (
            "Leave the result for the spoken cue. Keep all previous marks in place "
            "and add visible evidence without drawing on top of earlier ink."
        )
    return data


@pytest.mark.parametrize("field", ["composition", "drawing", "copied_sentence"])
def test_disallow_echo_in_either_turn_and_never_submit_a_third(tmp_path, scenes, field):
    job = scenes[0]
    calls = []

    def answer(request):
        system, message = json.loads(request.content)["messages"]
        assert "two equal strips" not in system["content"]
        assert "short literal description" not in system["content"]
        calls.append(json.loads(message["content"]))
        return reply(**_copied_field(field))

    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        for _ in range(2):
            with pytest.raises(RunError, match="after one correction"):
                direct(client=client, key=KEY, job=job, directory=tmp_path)
    assert len(calls) == 2
    assert calls[1].pop("repair").keys() == {"issue"}
    assert calls[0] == calls[1]
    assert not (tmp_path / "director.json").exists()
    assert not (tmp_path / "prompt.json").exists()


def test_interrupted_old_direction_uses_clean_correction_and_replays_both(tmp_path, scenes):
    job = scenes[0]
    previous = _request(job, None, previous_storyboard=True)
    assert "two equal strips" in previous["messages"][0]["content"]
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: reply(**_copied_field("drawing")))
    ) as client:
        exchange(tmp_path / "direction", client=client, key=KEY, url=ENDPOINT, body=previous)
    saved = tmp_path / "direction" / "request.json"
    recorded = saved.read_bytes()
    calls = []

    def repair(request):
        calls.append(1)
        assert b"two equal strips" not in request.content
        assert b"copied field instructions" in request.content
        return reply(**draft())

    with httpx.Client(transport=httpx.MockTransport(repair)) as client:
        director, prompt = direct(client=client, key=KEY, job=job, directory=tmp_path)
        assert director["beats"][0]["drawing"] == draft()["beats"]["ink_1"]["drawing"]
        assert "short literal description" not in prompt
    with httpx.Client(transport=httpx.MockTransport(offline)) as client:
        assert direct(client=client, key=KEY, job=job, directory=tmp_path) == (director, prompt)
    assert saved.read_bytes() == recorded
    assert len(calls) == 1


def test_frozen_echo_is_never_silently_regenerated(tmp_path, scenes):
    job = scenes[0]
    previous = _request(job, None, previous_storyboard=True)
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: reply(**_copied_field("composition")))
    ) as client:
        exchange(tmp_path / "direction", client=client, key=KEY, url=ENDPOINT, body=previous)
    frozen = tmp_path / "director.json"
    frozen.write_bytes(b"{}")
    with httpx.Client(transport=httpx.MockTransport(offline)) as client:
        with pytest.raises(RunError, match="Frozen direction"):
            direct(client=client, key=KEY, job=job, directory=tmp_path)
    assert frozen.read_bytes() == b"{}"
    assert not (tmp_path / "correction").exists()
