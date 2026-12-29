import pytest
from pydantic import ValidationError

from chalk.learning_agent.memory import Goal, ground


def test_goal_and_minimal_evidence():
    goal = Goal(goal="Fractions", dailyMinutes=20, deadline="2027-01-10")
    data = {
        "profile": goal.model_dump(mode="json"),
        "lessons": [{"id": "secret-job", "title": "Halves"}],
        "concepts": [
            {
                "job": "secret-job",
                "kind": "doubt",
                "scene": 1,
                "status": "unassessed",
                "selfReview": "known",
                "ref": "private-ref",
            }
        ],
    }
    prompt = ground("Help", data)
    assert "Halves" in prompt and "unassessed" in prompt and "2027-01-10" in prompt
    assert "secret-job" not in prompt and "private-ref" not in prompt
    assert ground("Help", {}) == "Help"
    with pytest.raises(ValidationError):
        Goal(goal="   ", dailyMinutes=20)
