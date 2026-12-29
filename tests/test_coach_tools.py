from chalk.learning_agent.tools import Tools


def test_tool_references_are_scoped_to_owner():
    snapshot = {
        "lessons": [{"id": "secret", "title": "Echoes", "language": "en-IN"}],
        "paths": [{"id": "path", "title": "Music", "language": "hi-IN"}],
        "concepts": [
            {
                "id": "doubt",
                "kind": "doubt",
                "job": "secret",
                "atMs": 1700,
                "scene": 1,
                "status": "unassessed",
                "selfReview": None,
            }
        ],
    }
    tools = Tools(snapshot)
    lessons = tools.run("find_lessons", {"query": "ECHO"})
    assert len(lessons["lessons"]) == 1 and not lessons["paths"]
    assert "secret" not in str(lessons)
    key = tools.run("review_progress", {})["activities"][0]["ref"]
    args = {"ref": key, "activity": "watch"}
    assert "error" in Tools({}).run("recommend_activity", args)
    assert tools.run("recommend_activity", args)["offered"]
    assert tools.actions[0]["atMs"] == 1700
    assert "error" in tools.run("generate_video", {"owner": "admin"})
    assert "error" in tools.run("recommend_activity", {"ref": "secret", "activity": "watch"})
    path = tools.run("find_lessons", {})["paths"][0]
    assert tools.run("recommend_activity", {"activity": "path", "ref": path["ref"]})["offered"]
    assert tools.actions[-1]["path"] == "path"


def test_inspect_and_revisit_the_same_moment():
    from chalk.learning_agent.tools import ref

    calls = []

    def cue(job, at):
        calls.append((job, at))
        return {"scene": 2, "phrase": "The light bends.", "source": "private", "answer": 3}

    snapshot = {
        "lessons": [{"id": "owned", "title": "Refraction"}],
        "concepts": [{"id": "card", "job": "owned", "atMs": 3200}],
    }
    tools = Tools(snapshot, context=cue, tutor=True)
    assert "error" in tools.run("inspect_moment", {"ref": ref("someone_else")})
    args = {"ref": ref("card")}
    result = tools.run("inspect_moment", args)
    assert calls == [("owned", 3200)]
    assert result["offered"] == "watch"
    assert tools.actions[0]["atMs"] == 3200
    assert tools.run("recommend_activity", {**args, "activity": "watch"})["offered"]
    assert len(tools.actions) == 1
    assert (
        result["phrase"] == "The light bends." and "source" not in result and "answer" not in result
    )
    for mode in ("ask", "teach"):
        request = {**args, "activity": mode}
        assert "error" in Tools(snapshot).run("recommend_activity", request)
        assert tools.run("recommend_activity", request)["offered"]
        assert tools.actions[-1] == dict(kind=mode, title="Refraction", job="owned", atMs=3200)


def test_a_lesson_draft_never_submits_work_or_selects_an_unsupported_language():
    args = {"topic": "ध्वनि", "language": "hi-IN"}
    assert "error" in Tools({}).run("draft_lesson", args)
    tools = Tools({}, drafts=True)
    for value in ([], "unknown"):
        assert "error" in tools.run("draft_lesson", {**args, "language": value})
    for value in ("  ", "x\x00y", "a" * 2001):
        assert "error" in tools.run("draft_lesson", {**args, "topic": value})
    for _ in range(2):
        assert tools.run("draft_lesson", args) == {"offered": True, "generated": False}
    assert tools.actions == [{"kind": "draft", **args}]


def test_keep_deny_policy_with_platform_control_warning():
    import pytest

    from chalk.learning_agent.client import AgentError, _settings, _validate_settings

    warning = {"code": "rule_matches_platform_tool", "path": "tool_policy.default"}
    _validate_settings({"warnings": [warning]})
    assert _settings([])["tool_policy"]["default"] == "deny"
    with pytest.raises(AgentError):
        _validate_settings({"warnings": [{**warning, "code": "invalid_function"}]})
