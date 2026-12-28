"""Scene direction contract and replay of already paid turns."""

import json

import httpx
import pytest

from chalk.direction import Beat, Direction, _compile, _request, direct
from chalk.lesson import LessonRequest
from chalk.paid import exchange
from chalk.planning import director_inputs, normalize_plan
from chalk.run import RunError
from chalk.sarvam import ENDPOINT

KEY = "test-only-direction-header"


@pytest.fixture
def job(orbit):
    req = LessonRequest(topic="Why do satellites orbit?", seconds=60)
    scene = director_inputs(normalize_plan(orbit, req), req)[1]
    return {**scene, "phrases": ["Throw the stone sideways.", "Gravity curves its path down."]}


def reply(**fields):
    data = {
        "composition": "A stone leaves a cliff at left and arcs to the right.",
        "beats": {
            "ink_2": {
                "position": "center, below stone",
                "drawing": "Blue curved path from the stone down toward Earth.",
                "labels": [{"text": "Path", "position": "above arc"}],
            },
            "ink_1": {
                "position": "left, at cliff edge",
                "drawing": "Orange oval stone on a steep grey cliff.",
                "labels": [],
            },
        },
        **fields,
    }
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": json.dumps(data)}, "finish_reason": "stop"}]},
    )


def offline(request):
    pytest.fail("A recorded direction must not submit a new request")


def test_only_new_art_decisions_are_generated(tmp_path, job):
    def serve(request):
        body = json.loads(request.content)
        schema = body["response_format"]["json_schema"]["schema"]
        assert schema["required"] == ["composition", "beats"]
        assert "teaching_point" not in schema["properties"]
        content = json.loads(body["messages"][1]["content"])
        assert content["teaching_point"] == job["scene_plan"]["micro_idea"]
        assert content["previous_layout"] == job["previous_scene"]["visual_topology"]
        assert list(content["spoken_phrases"].values()) == job["phrases"]
        return reply()

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        director, prompt = direct(client=client, key=KEY, job=job, directory=tmp_path)
    assert director["teaching_point"] == job["scene_plan"]["micro_idea"]
    assert director["script"] == " ".join(job["phrases"])
    assert [beat["phrase"] for beat in director["beats"]] == job["phrases"]
    board = json.loads(prompt)
    assert board["features"][0]["drawing"].startswith("Orange")
    assert board["allowed_text"] == [job["scene_plan"]["title"], "Path"]
    assert "heading alone" in board["lettering"]
    assert all(p not in prompt for p in job["phrases"])
    with httpx.Client(transport=httpx.MockTransport(offline)) as client:
        assert direct(client=client, key=KEY, job=job, directory=tmp_path) == (director, prompt)


def test_earlier_direction_keeps_original_art_and_receipt(tmp_path, job):
    original = "A sideways throw still accelerates downward."
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: reply(teaching_point=original))
    ) as client:
        exchange(
            tmp_path / "direction",
            client=client,
            key=KEY,
            url=ENDPOINT,
            body=_request(job, None, legacy=True),
        )
    with httpx.Client(transport=httpx.MockTransport(offline)) as client:
        director, prompt = direct(client=client, key=KEY, job=job, directory=tmp_path)
        assert director["teaching_point"] == original
        assert "Heading on one line in the top band" in json.loads(prompt)["lettering"]
        job["phrases"][0] = "Drop the stone."
        with pytest.raises(RunError, match="changed or corrupt"):
            direct(client=client, key=KEY, job=job, directory=tmp_path)


@pytest.mark.parametrize("calcium", [True, False])
def test_only_request_calcium_illustration_when_explained(job, calcium):
    job["topic"] = "How do neurons communicate?"
    job["scene_plan"]["title"] = "Messenger release"
    intro = "As calcium enters, a" if calcium else "A"
    job["phrases"] = [
        f"{intro} vesicle fuses with the membrane.",
        "The messengers diffuse across.",
    ]
    direction = Direction(
        teaching_point="Vesicle fusion releases messengers.",
        composition="A blue terminal faces a peach dendrite.",
        beats=[
            Beat(position="left", drawing="A round sac continuous with the terminal.", labels=[]),
            Beat(position="center", drawing="Teal dots in the gap.", labels=[]),
        ],
    )
    _, prompt = _compile(job, direction)
    assert ("calcium" in json.loads(prompt)["anatomy"]) is calcium


@pytest.mark.parametrize("opening", [True, False])
def test_closed_vesicles_until_the_spoken_release(job, opening):
    job.update(
        topic="How do neurons communicate?",
        is_opening=opening,
        phrases=[
            "How does a message cross the gap?",
            "Voltage travels along the axon to a terminal full of vesicles.",
            "Calcium ions enter the cytoplasm through channels.",
        ],
    )
    job["scene_plan"].update(
        title="Impulse arrival",
        micro_idea="Calcium enters the sending terminal.",
        visual_topology="Show an open pocket at right and teal dots crossing the gap.",
    )
    draft = Direction(
        teaching_point="Calcium enters the terminal.",
        composition="Teal dots crossing the gap.",
        beats=[
            Beat(position="left", drawing="An open pocket with scattered dots.", labels=[])
            for _ in job["phrases"]
        ],
    )
    art = json.loads(_request(job, None)["messages"][1]["content"])
    _, prompt = _compile(job, draft)
    board = json.loads(prompt)
    assert art["layout_guide"] == board["layout"]
    assert art["palette_for_visible_parts_only"] == board["palette_for_visible_features_only"]
    assert "closed round vesicles" in board["layout"]
    assert "axon" in board["layout"] and "arrow" in board["layout"]
    assert "calcium ions enter" in board["layout"] and "blue cytoplasm" in board["layout"]
    assert "free of dots and arrows" in board["anatomy"]
    for text in (str(art), prompt):
        for premature in (
            "open pocket",
            "crossing the gap",
            "fused sac",
            "fusion site",
            "receptors",
        ):
            assert premature not in text
    job["phrases"] = ["The terminal holds tiny sacs.", "These are vesicles."]
    art = json.loads(_request(job, None)["messages"][1]["content"])
    assert "calcium" not in art["layout_guide"] and "closed" in art["layout_guide"]


def test_release_receiving_and_source_guided_synapses_keep_their_existing_requests(job):
    job["topic"] = "How do neurons communicate?"
    for scene in (
        {"phrases": ["The vesicles are fusing with the terminal.", "Their contents diffuse."]},
        {"phrases": ["Vesicles release neurotransmitters.", "The molecules cross the gap."]},
        {
            "phrases": ["After release, molecules diffuse.", "Receptors bind them."],
            "is_finale": True,
        },
        {
            "phrases": ["The sacs are vesicles.", "Calcium enters."],
            "notes": {"mode": "teach", "concepts": []},
        },
    ):
        request = {**job, **scene}
        assert _request(request, None) == _request(request, None, prior_prompts=True)


def test_old_synapse_receipt_replays_only_for_the_exact_original_phrases(tmp_path, job):
    job["topic"] = "How do neurons communicate?"
    job["phrases"] = ["The terminal holds vesicles.", "Calcium enters the terminal."]
    with httpx.Client(transport=httpx.MockTransport(lambda _: reply())) as client:
        exchange(
            tmp_path / "direction",
            client=client,
            key=KEY,
            url=ENDPOINT,
            body=_request(job, None, prior_prompts=True),
        )
    with httpx.Client(transport=httpx.MockTransport(offline)) as client:
        _, prompt = direct(client=client, key=KEY, job=job, directory=tmp_path)
        assert "open pocket" in json.loads(prompt)["layout"]
        job["phrases"][1] = "Calcium ions now enter the terminal."
        with pytest.raises(RunError, match="changed or corrupt"):
            direct(client=client, key=KEY, job=job, directory=tmp_path)


@pytest.mark.parametrize(
    ("topic", "anchor"),
    [("A fixed pulley", "load on the LEFT"), ("Why is the sky blue?", "scattered blue ray")],
)
def test_physical_reference_is_shared_by_independent_directors(job, topic, anchor):
    from chalk import sarvam, voiceover
    from chalk.lesson import LessonRequest

    job["topic"] = topic
    plan = sarvam.request_body(LessonRequest(topic=topic))
    assert anchor in plan["messages"][0]["content"]
    script = voiceover._request([job], None)["messages"][1]["content"]
    assert anchor not in script
    assert "constant speed" in script or "White sunlight" in script
    body = json.loads(_request(job, None)["messages"][1]["content"])
    assert anchor in body["physical_reference"]
    direction = Direction(
        teaching_point="A shared explanation",
        composition="One connected drawing",
        beats=[Beat(position="left", drawing="A shape", labels=[]) for _ in job["phrases"]],
    )
    _, board = _compile(job, direction)
    assert json.loads(board)["physical_reference"] == body["physical_reference"]


def test_hook_is_a_planning_role_unless_it_is_the_subject(job):
    job["scene_plan"].update(story_role="hook", title="Sky Color Hook")

    def content():
        return json.loads(_request(job, None)["messages"][1]["content"])["heading"]

    assert content() == "Sky Color"
    job["topic"] = "How do fishing hooks work?"
    job["scene_plan"]["title"] = "Fishing Hook"
    assert content() == "Fishing Hook"


def test_direction_does_not_mix_gravity_and_lift_arrows(job):
    job["topic"] = "How does a fixed pulley lift a load?"
    job["lesson_plan"]["visual_conventions"] = [
        "Blue circle for the wheel.",
        "Downward weight arrow at the load.",
    ]
    job["scene_plan"]["visual_topology"] = "Downward weight arrow at the load."
    description = json.loads(_request(job, None)["messages"][1]["content"])
    assert description["visual_conventions"] == ["Blue circle for the wheel."]
    assert "Downward weight arrow" not in str(description)
    assert "UP arrow" in description["physical_reference"]
    assert "DOWN " in description["physical_reference"]
    job["topic"] = "Draw a free-body diagram of a fixed pulley"
    assert "physical_reference" not in json.loads(_request(job, None)["messages"][1]["content"])
