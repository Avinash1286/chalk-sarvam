from pydantic import ConfigDict, Field

from .core import PlanError
from .planning import StrictModel, V15Scene


class RevisedV15Scenes(StrictModel):
    model_config = ConfigDict(title="RevisedCuedScenes")
    scenes: list[V15Scene] = Field(min_length=1, max_length=14)


class FlaggedScriptIssue(StrictModel):
    scene_id: str
    quote: str = Field(min_length=1)
    reasoning: str = Field(min_length=1)
    suggested_correction: str = Field(min_length=1)


class FastScriptReview(StrictModel):
    issues: list[FlaggedScriptIssue] = Field(default_factory=list)


def check_fast_script_review(value, board, reviewed_ids: set[str]):
    review = FastScriptReview.model_validate(value).model_dump()
    by_id = {scene["id"]: scene for scene in board["scenes"]}
    for item in review["issues"]:
        sid = item["scene_id"]
        if sid not in reviewed_ids or sid not in by_id:
            raise PlanError(f"FastScriptReview flagged an unexpected scene_id: {sid}")
        if not item["quote"].strip() or item["quote"] not in by_id[sid]["narration"]:
            raise PlanError(f"FastScriptReview quote must appear verbatim in {sid} narration")
        if not item["reasoning"].strip() or not item["suggested_correction"].strip():
            raise PlanError(f"FastScriptReview needs an explanation and a correction for {sid}")
    return review


def scene_visuals_unchanged(before: dict, after: dict) -> bool:
    """A correction can reverse a relationship while keeping the same graphic IDs."""
    if any(
        before.get(key) != after.get(key)
        for key in ("title", "heading_beat_id", "visual_explanation")
    ):
        return False
    b_beats = before.get("beats", [])
    a_beats = after.get("beats", [])
    if len(b_beats) != len(a_beats):
        return False
    for b, a in zip(b_beats, a_beats, strict=True):
        if (
            b.get("id") != a.get("id")
            or b.get("illustration") != a.get("illustration")
            or b.get("graphic_ids") != a.get("graphic_ids")
            or b.get("painted_text") != a.get("painted_text")
        ):
            return False
    return True
