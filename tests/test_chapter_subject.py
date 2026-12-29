"""Path context informs the planner without selecting unrelated subject rules."""

import json
import re

import httpx
import pytest

from chalk import brief
from chalk.assets import _load
from chalk.lesson import LessonRequest
from chalk.paths import ChapterSettings, chapter_brief
from chalk.planning import director_inputs, normalize_plan
from chalk.run import RunError, submit
from chalk.sarvam import request_body
from chalk.storyboard import compact, prompts, synapse
from tests.plan_stream import plan_response


def chapter(title="Reading charts", objective="Compare the two plotted sequences."):
    path = {
        "status": "ready",
        "language": "en-IN",
        "level": "intermediate",
        "title": "Mechanics and prediction",
        "chapters": [
            {"title": "Finding values", "objective": "Use binary search."},
            {"title": title, "objective": objective, "diagnostic": {"correct": False}},
            {"title": "How neurons communicate", "objective": "Describe a synapse."},
        ],
    }
    settings = ChapterSettings(language="en-IN", seconds=60, pace="normal")
    return chapter_brief(path, 1, settings).planner_request()


def test_planner_keeps_context_but_directors_follow_only_the_current_subject(orbit):
    request = chapter()
    original = request.topic
    focus = "Reading charts\nCompare the two plotted sequences."
    standalone = request.model_copy(update={"topic": focus})
    for feedback in ("", "Use complete sentences."):
        system, message = request_body(request, feedback=feedback)["messages"]
        task = json.loads(message["content"])
        assert task["topic"] == focus
        context = task.pop("chapter_context")
        assert f"{focus}\n{context}" == original
        assert "intermediate" in context and "first principles" in context
        assert task == brief.lesson_brief(standalone)
        assert synapse.PLAN not in system["content"]
        assert "introductory search" not in system["content"]
        assert "Distinguish motion from force" not in system["content"]
        assert "This objective takes priority" in system["content"]
        assert "explain its job" in system["content"]
    plan = normalize_plan(orbit, request)
    ordinary = director_inputs(plan, standalone)
    assert director_inputs(plan, request, plan_version=1) == ordinary
    for job, reference in zip(director_inputs(plan, request), ordinary, strict=True):
        assert job == {**reference, "chapter_objective": "Compare the two plotted sequences."}
        wire = prompts.sarvam_body("SceneDirection", compact.teaching_task(job))
        system, body = wire["messages"]
        assert "A visible label alone" in system["content"]
        assert "How neurons communicate" not in body["content"]
        assert "chapter_context" not in body["content"]
        assert "chapter_objective" not in str(prompts.sarvam_body("SceneDirection", reference))
    assert request.topic == original


def test_current_objective_still_selects_the_subject():
    request = chapter("Passing a signal", "Explain how neurons communicate.")
    system, message = request_body(request)["messages"]
    assert synapse.PLAN in system["content"]
    assert json.loads(message["content"])["quality_contract"]["relevant_subject_rules"]


def test_chapter_labels_follow_the_bound_script_without_adding_extra_narration(orbit):
    objective = "Identify the input, hidden and output layers."
    request = chapter("What is a neural network?", objective)
    plan = normalize_plan(orbit, request)
    job = director_inputs(plan, request)[0]
    job["scene_plan"].update(
        spoken_steps=[
            "A picture goes in through the input layer.",
            "Hidden layers combine features into useful patterns.",
            "The output layer scores the possible answers.",
        ],
        handoff_question="",
        target_words=23,
    )
    task = compact.teaching_task(job)
    assert compact.score(task)
    system, message = prompts.sarvam_body("SceneDirection", task)["messages"]
    assert json.loads(message["content"])["task"]["chapter_objective"] == objective
    assert "short label beside it on the same beat" in system["content"]
    assert "A visible label alone" not in system["content"]


def test_ordinary_multiline_prompt_is_preserved():
    text = "Reading charts\nCompare two cases.\nLearning path: How neurons communicate"
    task = brief.lesson_brief(LessonRequest(topic=text))
    assert task["topic"] == text and "chapter_context" not in task


@pytest.mark.parametrize("historical", [False, True])
def test_chapter_replay_requires_the_original_director_inputs(
    historical, tmp_path, monkeypatch, orbit
):
    request = chapter("Satellite orbits", "Explain a falling stone.")
    with monkeypatch.context() as patch:
        if historical:
            # Reproduce an older planner that passed the entire path to subject matching.
            patch.setattr(brief, "_CHAPTER_HEADER", re.compile(r"(?!)"))
        with httpx.Client(transport=httpx.MockTransport(lambda _: plan_response(orbit))) as client:
            submit(
                request,
                key="offline-speech",
                cerebras_key="offline-author",
                client=client,
                root=tmp_path,
                run_id="chapter",
            )
    folder = tmp_path / "chapter"
    original, jobs = _load(folder)
    assert original == request
    expected = request.topic if historical else "Satellite orbits\nExplain a falling stone."
    assert all(job["topic"] == expected for job in jobs)
    (folder / "directors.json").write_bytes(b"[]")
    with pytest.raises(RunError, match="unmodified plan"):
        _load(folder)
