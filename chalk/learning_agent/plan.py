"""Ground a timetable in an existing path or propose a new, unbilled outline."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..languages import Language
from .curriculum import build_curriculum
from .memory import Goal


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    goal: str = Field(min_length=3, max_length=350)
    dailyMinutes: int = Field(ge=1, le=1440)
    language: Language
    level: Literal["beginner", "intermediate", "advanced"] = "beginner"
    deadline: date | None = None
    pathRef: str | None = None
    chapters: list[str] = Field(default_factory=list, max_length=6)


def plan(tools, args):
    try:
        req = Proposal.model_validate(args)
    except ValidationError:
        return {
            "error": "Use a concise topic, a supported language, valid minutes and an ISO date."
        }
    path = tools.paths.get(req.pathRef or "")
    if req.pathRef and not path:
        return {"error": "Use an exact reference from the current paths."}
    if not path:
        if (
            len(req.chapters) < 3
            or len({c.casefold() for c in req.chapters}) != len(req.chapters)
            or any(not c or len(c) > 120 for c in req.chapters)
        ):
            return {"error": "Supply 3-6 distinct short chapter names ordered by prerequisite."}
        path = {
            "id": None,
            "title": req.goal,
            "chapters": [
                {
                    "index": i,
                    "title": title,
                    "practice": "pending",
                    "diagnostic": "pending",
                    "completed": False,
                    "jobId": None,
                }
                for i, title in enumerate(req.chapters)
            ],
        }
    result = build_curriculum(
        path,
        today=tools.today,
        daily_minutes=req.dailyMinutes,
        deadline=req.deadline,
        concepts=tools.data.get("concepts", []),
    )
    goal = Goal(goal=req.goal, dailyMinutes=req.dailyMinutes, deadline=req.deadline)
    tools.actions.append(
        {
            "kind": "plan",
            "title": path["title"],
            "schedule": result,
            "goal": goal.model_dump(mode="json", exclude_none=True),
            "language": req.language,
            "level": req.level,
        }
    )
    return {
        "shown": True,
        "newOutline": not bool(path["id"]),
        "title": path["title"],
        "start": result["days"][0]["date"] if result["days"] else None,
        **{k: result[k] for k in ("totalMinutes", "feasible", "minimumDailyMinutes", "finishDate")},
        "firstSteps": [a["title"] for a in result["days"][0]["activities"]][:3]
        if result["days"]
        else [],
    }
