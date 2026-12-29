"""Adaptive schedule over a Stage 26B learningSnapshot, without any provider calls."""

from copy import deepcopy
from datetime import date, timedelta

import pytest

from chalk.learning_agent.curriculum import build_curriculum

TODAY = date(2028, 2, 28)


def chapter(index, **changes):
    return {
        "index": index,
        "title": ["समान भाग", "भिन्न", "व्यावहारिक प्रयोग"][index],
        "jobId": None,
        "diagnostic": "pending",
        "practice": "pending",
        "completed": False,
        **changes,
    }


def plan(*chapters, minutes=30, today=TODAY, deadline=None, concepts=()):
    return build_curriculum(
        {"id": "math", "chapters": list(chapters)},
        today=today,
        daily_minutes=minutes,
        deadline=deadline,
        concepts=concepts,
    )


def activities(result):
    return [a for day in result["days"] for a in day["activities"]]


def kinds(result):
    return [a["kind"] for a in activities(result)]


def test_returns_to_missing_prerequisite_before_an_application_and_adapts_after_checks():
    parts = [chapter(0, diagnostic=False), chapter(1, diagnostic=True), chapter(2)]
    original = deepcopy(parts)
    first = plan(*parts)
    assert parts == original
    assert kinds(first) == [
        "review",
        "lesson",
        "practice",
        "recap",
        "practice",
        "diagnostic",
        "lesson",
        "practice",
    ]
    assert activities(first)[0]["title"] == "समान भाग"
    parts[0]["practice"] = True
    parts[1]["practice"] = False
    after = plan(*parts)
    assert activities(after)[0]["chapter"] == 1
    assert kinds(after) == ["review", "diagnostic", "lesson", "practice"]
    assert after["totalMinutes"] < first["totalMinutes"]


def test_uses_measured_duration_and_keeps_the_original_lesson_on_split_days():
    result = plan(
        chapter(0, title="Ocean currents", jobId="earth", seconds=121, diagnostic="skipped"),
        minutes=1,
        deadline=TODAY,
    )
    assert result["totalMinutes"] == 5
    assert result["minimumDailyMinutes"] == 5
    assert not result["feasible"]
    assert result["finishDate"] == "2028-03-03"
    assert all(day["minutes"] == 1 for day in result["days"])
    assert kinds(result) == ["review", "lesson", "lesson", "lesson", "practice"]
    clips = activities(result)[1:-1]
    assert [item["atMs"] for item in clips] == [0, 60_000, 120_000]
    assert all(item["jobId"] == "earth" for item in clips)


def test_updated_deadline_combines_chapters_without_omitting_pending_work():
    chapters = [chapter(i) for i in range(3)]
    relaxed = plan(*chapters, deadline=TODAY + timedelta(days=6))
    assert [day["date"] for day in relaxed["days"]] == ["2028-02-28", "2028-02-29", "2028-03-01"]
    tight = plan(*chapters, minutes=11, deadline=TODAY + timedelta(days=1))
    assert tight["feasible"]
    assert tight["minimumDailyMinutes"] == 11
    assert tight["finishDate"] == "2028-02-29"
    assert tight["totalMinutes"] == relaxed["totalMinutes"] == 21
    assert [day["minutes"] for day in tight["days"]] == [11, 10]
    missed = plan(*chapters, today=date(2028, 3, 1), deadline=TODAY)
    assert not missed["feasible"]
    assert missed["minimumDailyMinutes"] is None
    assert missed["days"][0]["date"] == "2028-03-01"


def test_no_retry_of_locked_prediction_or_application_and_no_claim_from_self_review():
    current = chapter(0, jobId="music", completed=True, diagnostic="skipped", practice="skipped")
    other = {"job": "other", "kind": "teachback", "status": "demonstrated"}
    card = {"job": "music", "kind": "teachback", "status": "unassessed", "selfReview": "known"}
    assert kinds(plan(current, concepts=[other, card])) == ["review", "teachback"]
    card["status"] = "demonstrated"
    done = plan(current, concepts=[card])
    assert done["days"] == []
    assert done["finishDate"] is None
    assert done["totalMinutes"] == 0


def test_missed_diagram_reopens_the_exact_scene_even_after_a_correct_application():
    item = chapter(1, jobId="circuits", completed=True, diagnostic=True, practice=True)
    evidence = {
        "job": "circuits",
        "kind": "identify",
        "status": "needs_practice",
        "scene": 2,
        "selfReview": "known",
        "atMs": 75_000,
    }
    result = plan(item, concepts=[evidence])
    assert kinds(result) == ["review", "teachback"]
    assert activities(result)[0]["atMs"] == 75_000
    assert activities(result)[0]["jobId"] == "circuits"
    evidence["status"] = "demonstrated"
    assert not activities(plan(item, concepts=[evidence]))


def test_overlapping_mistakes_have_one_review_per_scene_in_playback_order():
    item = chapter(0, jobId="geometry", completed=True, diagnostic=True, practice=True)
    card = {"job": "geometry", "kind": "match", "status": "needs_practice"}
    evidence = [
        dict(card, scene=2, atMs=30_000),
        dict(card, scene=1, atMs=8_000, kind="teachback"),
        dict(card, scene=1, atMs=2_000),
    ]
    result = plan(item, concepts=evidence)
    assert [a["atMs"] for a in activities(result) if a["kind"] == "review"] == [2_000, 30_000]
    assert result["totalMinutes"] == 4


def test_no_question_chapter_never_links_to_a_missing_assessment():
    old = chapter(0, diagnostic=None, practice=None)
    assert kinds(plan(old)) == ["lesson"]
    old.update(jobId="lesson", completed=True)
    assert kinds(plan(old)) == ["teachback"]
    assert kinds(plan(chapter(2, completed=True))) == ["practice"]


@pytest.mark.parametrize("minutes", [0, -1, True, 1.2, 1441])
def test_invalid_budget_does_not_schedule(minutes):
    with pytest.raises(ValueError, match="Daily minutes"):
        plan(chapter(0), minutes=minutes)


def test_plan_action_uses_accepted_clock_and_never_starts_work():
    from datetime import date

    from chalk.learning_agent.tools import Tools

    tools = Tools({}, date(2026, 12, 29))
    request = {
        "goal": "Budgeting",
        "level": "advanced",
        "dailyMinutes": 10,
        "deadline": "2026-12-31",
        "language": "en-IN",
        "chapters": ["Income", "Categorise spending", "Check surplus"],
    }
    result = tools.run("plan_study", request)
    assert result["feasible"] and result["newOutline"] and result["finishDate"] == "2026-12-31"
    assert tools.actions[0]["schedule"]["pathId"] is None
    assert tools.actions[0]["level"] == "advanced"
    from chalk.learning_agent.tools import FUNCTIONS

    schema = next(f for f in FUNCTIONS if f["name"] == "plan_study")["parameters"]
    assert "advanced" in schema["properties"]["level"]["enum"]
    assert tools.actions[0]["goal"]["dailyMinutes"] == 10
    assert "error" in tools.run("plan_study", {**request, "pathRef": "unknown"})
    assert "error" in tools.run("plan_study", {**request, "language": "unknown"})
    assert len(tools.actions) == 1
