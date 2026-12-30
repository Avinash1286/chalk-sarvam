"""Long but complete teaching drafts must retain their content and provenance."""

import json

import httpx
import pytest

from chalk import direction, sarvam
from chalk.lesson import LessonRequest
from chalk.planning import director_inputs, normalize_plan
from tests.plan_stream import plan_response
from tests.test_source_planner import TOPIC, cited, material


def test_repeated_references_count_distinct_sources_before_validation(orbit):
    request = LessonRequest(topic=TOPIC, seconds=60, notes=material())
    draft = cited(orbit)
    scene = draft["scenes"][1]
    scene["source_ids"] = [" c7 ", "c7", "c2"] * 16
    scene["spoken_steps"] = [f"Observe position {i}." for i in range(1, 13)]
    raw = plan_response(draft, "length").content
    plan, _ = sarvam.read_reply(raw, request, streaming=True)
    assert plan.scenes[1].source_ids == ["c7", "c2"]
    assert " ".join(plan.scenes[1].spoken_steps) == " ".join(scene["spoken_steps"])
    job = director_inputs(plan, request)[1]
    assert [c["id"] for c in job["notes"]["concepts"]] == ["c7", "c2"]

    # An unknown source at the end must not disappear behind a prefix cutoff.
    scene["source_ids"].append("c99")
    with pytest.raises(sarvam.ReplyError, match="invalid_plan"):
        sarvam.read_reply(plan_response(draft, "length").content, request, streaming=True)


@pytest.mark.parametrize("case", ["complete", "historical", "missing_beat"])
def test_complete_direction_at_provider_boundary_replays_the_approved_turn(
    tmp_path, orbit, monkeypatch, case
):
    request = LessonRequest(topic=TOPIC, seconds=60)
    job = director_inputs(normalize_plan(orbit, request), request)[0]
    job["phrases"] = ["A stone falls.", "Gravity pulls it toward Earth."]
    calls = []

    def respond(_):
        calls.append(True)
        draft = {
            "composition": "Stone above Earth" if len(calls) == 1 else "Stone falling to Earth",
            "beats": {
                "ink_1": {"drawing": "A stone.", "position": "center", "labels": []},
                "ink_2": {"drawing": "The blue Earth.", "position": "below", "labels": []},
            },
        }
        if case == "missing_beat" and len(calls) == 1:
            del draft["beats"]["ink_2"]
        response = {
            "message": {"content": json.dumps(draft)},
            "finish_reason": "length" if len(calls) == 1 else "stop",
        }
        return httpx.Response(200, json={"choices": [response]})

    if case == "historical":
        exchange = direction.exchange

        def old_exchange(folder, **kwargs):
            # Older paid turns had no boundary recovery marker on their receipts.
            raw = exchange(folder, **kwargs)
            path = folder / "receipt.json"
            receipt = json.loads(path.read_bytes())
            receipt.pop("allow_complete_length")
            path.write_text(json.dumps(receipt), encoding="utf-8")
            return raw

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        args = dict(client=client, key="test", job=job, directory=tmp_path)
        with monkeypatch.context() as patch:
            if case == "historical":
                patch.setattr(direction, "exchange", old_exchange)
            accepted = direction.direct(**args)
        assert direction.direct(**args) == accepted
        assert len(calls) == (1 if case == "complete" else 2)
