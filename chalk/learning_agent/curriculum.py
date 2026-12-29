"""Estimate the next study sessions from one owner's ordered path and current evidence."""

from collections.abc import Iterable
from datetime import date, timedelta
from math import ceil


def _activities(chapter: dict, evidence: list[dict]):
    """One-minute checks around a measured clip or a five-minute new lesson allowance."""
    prediction, practice = chapter["diagnostic"], chapter["practice"]
    video = chapter["jobId"]
    # The path's application question supersedes the initial prediction. An
    # independent mistake in the drawing still deserves a targeted review.
    # A diagram and a teach-back can flag the same scene. Revisit it once,
    # starting from the earliest flagged moment in playback order.
    missed: dict[int, int] = {}
    for item in evidence:
        if item["status"] == "needs_practice":
            scene, moment = item["scene"], item["atMs"]
            missed[scene] = min(moment, missed.get(scene, moment))
    explained = any(
        item["kind"] == "teachback" and item["status"] == "demonstrated" for item in evidence
    )
    if missed:
        for moment in sorted(missed.values()):
            yield "review", 1, moment
            yield "teachback", 1, moment
    elif practice is True:
        return
    elif practice is False or practice == "skipped":
        # First attempts are immutable. Revisit the explanation and use a
        # different assessment instead of submitting the locked check again.
        if not explained:
            yield "review", 1, None
            if video:
                yield "teachback", 1, None
    elif not chapter["completed"] and not explained:
        if prediction == "pending":
            yield "diagnostic", 1, None
        if prediction is True:
            yield "recap", 1, None
        else:
            if prediction is False or prediction == "skipped":
                yield "review", 1, None
            seconds = chapter.get("seconds") or 300
            yield "lesson", ceil(seconds / 60), 0 if video else None
    if practice == "pending":
        yield "practice", 1, None
    elif practice is None and video and not explained and not missed:
        # Older paths can lack both checks. Completion alone isn't an assessment.
        yield "teachback", 1, None


def build_curriculum(
    path: dict,
    *,
    today: date,
    daily_minutes: int,
    deadline: date | None = None,
    concepts: Iterable[dict] = (),
) -> dict:
    """Plan against local calendar dates, including the deadline itself.

    The path worker orders prerequisites before their applications. Preserve
    that order. Only recommendation data leaves this function. It never marks
    work complete, requests a video or changes a spaced review interval.
    """
    if type(daily_minutes) is not int or not 1 <= daily_minutes <= 1440:
        raise ValueError("Daily minutes must be between 1 and 1440.")
    by_job: dict[str, list[dict]] = {}
    for item in concepts:
        by_job.setdefault(item["job"], []).append(item)
    groups = [
        (chapter, list(_activities(chapter, by_job.get(chapter["jobId"], []))))
        for chapter in path["chapters"]
    ]
    available = (deadline - today).days + 1 if deadline else None
    costs = [sum(minutes for _, minutes, _ in steps) for _, steps in groups]
    # Prefer one chapter per session when there is time to do that. A tight
    # deadline combines adjacent chapters without dropping prerequisites.
    separate = available is not None and sum(ceil(m / daily_minutes) for m in costs) <= available
    days: list[dict] = []
    for chapter, steps in groups:
        new_day = separate
        for kind, minutes, at_ms in steps:
            while minutes:
                if new_day or not days or days[-1]["minutes"] == daily_minutes:
                    day = today + timedelta(days=len(days))
                    days.append({"date": day.isoformat(), "minutes": 0, "activities": []})
                    new_day = False
                session = days[-1]
                duration = min(minutes, daily_minutes - session["minutes"])
                session["activities"].append(
                    {
                        "chapter": chapter["index"],
                        "title": chapter["title"],
                        "kind": kind,
                        "minutes": duration,
                        "jobId": chapter["jobId"],
                        "atMs": at_ms,
                    }
                )
                minutes -= duration
                session["minutes"] += duration
                if at_ms is not None:
                    at_ms += duration * 60_000

    total = sum(costs)
    return {
        "pathId": path["id"],
        "dailyMinutes": daily_minutes,
        "deadline": deadline.isoformat() if deadline else None,
        "feasible": not days or available is None or len(days) <= available,
        "finishDate": days[-1]["date"] if days else None,
        "totalMinutes": total,
        "minimumDailyMinutes": ceil(total / available) if available and available > 0 else None,
        "days": days,
    }
