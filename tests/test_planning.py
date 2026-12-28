from copy import deepcopy

import pytest
from pydantic import ValidationError

from chalk.languages import LANGUAGES
from chalk.lesson import LessonPlan, LessonRequest
from chalk.planning import director_inputs, distribute_words, normalize_plan


@pytest.mark.parametrize("language", LANGUAGES)
def test_language_budget_supports_short_lessons_at_every_pace(language):
    for pace in ("slow", "normal", "brisk"):
        req = LessonRequest(topic="What is a cloud?", seconds=30, language=language, pace=pace)
        words = distribute_words(req.target_words, [40, 60])
        assert min(words) >= 20
        assert sum(words) == req.target_words
        if pace == "normal":
            expected = {"ta-IN": 51, "te-IN": 48, "kn-IN": 51, "ml-IN": 57}
            assert req.target_words == expected.get(language, 66)


@pytest.mark.parametrize(
    "seconds,scenes", [(30, 2), (60, 3), (90, 5), (120, 6), (180, 9), (240, 12), (300, 14)]
)
@pytest.mark.parametrize("pace", ["slow", "normal", "brisk"])
def test_lengths_and_extreme_weights(seconds, scenes, pace):
    req = LessonRequest(topic="Explain orbits", seconds=seconds, pace=pace)
    assert req.scene_count == scenes
    for position in range(scenes):
        weights = [10] * scenes
        weights[position] = 600
        words = distribute_words(req.target_words, weights)
        assert min(words) >= 20
        assert sum(words) == req.target_words
        if scenes == 3:
            assert words[0] <= round(req.target_words / 3)
        if scenes >= 4:
            assert words[0] == round(1.15 * req.target_words / scenes)


def test_opening_is_short_without_losing_words():
    assert distribute_words(132, [80, 26, 26]) == [44, 44, 44]
    assert distribute_words(132, [24, 54, 54]) == [24, 54, 54]
    assert LessonRequest(topic="  Why do we orbit?  ").seconds == 180
    assert LessonRequest(topic="Explain gravity", seconds=60).target_words == 132


@pytest.mark.parametrize(
    "bad",
    [
        {"topic": "tiny"},
        {"topic": "x" * 2001},
        {"topic": "bad\x00topic here"},
        {"seconds": 45},
        {"pace": "quick"},
        {"seconds": "60"},
        {"api_key": "private"},
    ],
)
def test_guard_contract(bad):
    with pytest.raises(ValidationError):
        LessonRequest.model_validate({"topic": "Explain orbits", **bad})


def test_neighbor_state_and_return_to_hook(orbit):
    req = LessonRequest(topic="Why do we orbit?", seconds=60)
    orbit["heading_placement"] = {"alignment": "left", "user_quote": "align the heading left"}
    orbit["scenes"][0]["id"] = "s99"
    original = deepcopy(orbit)
    plan = normalize_plan(orbit, req)
    assert orbit == original
    assert plan.heading_placement.alignment == "center"
    assert plan.scenes[1].story_role == "worked_example"
    first, middle, end = director_inputs(plan, req)
    assert first["previous_scene"] is end["next_scene"] is None
    assert first["callback_board"]["id"] == "s03"
    assert end["callback_board"]["id"] == "s01"
    assert middle["previous_scene"]["handoff_question"] == "Why does a satellite stay up?"
    assert middle["next_scene"]["opens_on"] == "Keep the falling arc"
    assert sum(s.target_words for s in plan.scenes) == 132
    assert LessonPlan.model_validate_json(plan.model_dump_json()) == plan


def test_verbatim_heading(orbit):
    req = LessonRequest(topic="Explain gravity, align titles right", seconds=60)
    orbit["heading_placement"] = {"alignment": "right", "user_quote": "align titles right"}
    assert normalize_plan(orbit, req).heading_placement.alignment == "right"


def test_incomplete_or_unknown_content_is_rejected(orbit):
    with pytest.raises(ValueError):
        normalize_plan(orbit, LessonRequest(topic="Explain orbits", seconds=120))
    orbit["scenes"][1]["unexpected"] = "extra"
    with pytest.raises(ValidationError):
        normalize_plan(orbit, LessonRequest(topic="Explain orbits", seconds=60))
