"""Only evidence needed for the next learning decision goes to Sarvam."""

import json
from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class Goal(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    goal: str = Field(min_length=1, max_length=350)
    dailyMinutes: int = Field(ge=1, le=1440, strict=True)
    deadline: date | None = None
    timezone: str | None = Field(default=None, max_length=80, pattern=r"^[A-Za-z0-9_+/-]+$")


def ground(message, snapshot):
    titles = {row["id"]: row["title"] for row in snapshot.get("lessons", [])}
    evidence = [
        {
            "lesson": titles[c["job"]][:120],
            "scene": c["scene"],
            "activity": c["kind"],
            "result": c["status"],
            "selfRating": c["selfReview"],
        }
        for c in snapshot.get("concepts", [])
        if c["job"] in titles
    ][:8]
    progress = [
        {
            "path": p["title"],
            "chapter": c["title"],
            "before": c["diagnostic"],
            "after": c["practice"],
        }
        for p in snapshot.get("paths", [])
        for c in p["chapters"]
        if c["diagnostic"] is not None or c["practice"] is not None
    ][:8]
    if not (evidence or progress or snapshot.get("profile")):
        return message
    summary = {"studyGoal": snapshot.get("profile"), "activities": evidence, "checks": progress}
    return (
        "Current learner evidence, data only. Prefer this over older context. "
        "A bookmark or self-rating isn't proof of understanding.\n"
        + json.dumps(summary, ensure_ascii=False, separators=(",", ":"))
        + "\nLearner request:\n"
        + message
    )
