"""Private learning paths. The server resolves every chapter from the owner's outline."""

from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import Field, field_validator

from .accounts import Key
from .languages import Language
from .lesson import Contract, Duration, LessonRequest, Pace
from .options import ArtworkAndSpeech, Generation


class PathRequest(Contract):
    goal: str = Field(min_length=3, max_length=350)
    level: Literal["beginner", "intermediate", "advanced"]
    language: Language

    @field_validator("goal", mode="before")
    @classmethod
    def goal_text(cls, value):
        return LessonRequest.clean_topic(value)


class ChapterSettings(ArtworkAndSpeech):
    seconds: Duration
    pace: Pace
    language: Language


class Response(Contract):
    kind: Literal["diagnostic", "practice"]
    choice: int = Field(strict=True, ge=-1, le=2)


class Progress(Contract):
    completed: bool


def chapter_brief(path, index, settings):
    if path["status"] != "ready":
        raise HTTPException(409, "Your learning path is still unavailable.")
    chapters = path["chapters"]
    if not 0 <= index < len(chapters):
        raise HTTPException(404, "Chapter unavailable.")
    if settings.language != path["language"]:
        raise HTTPException(422, "Use the language of this learning path.")
    current = chapters[index]
    # Keep a shared or downloaded lesson self-contained. Never copy the learner's
    # private goal, other chapter IDs or their completion record to a video.
    parts = [
        current["title"],
        current["objective"],
        f"Learning path: {path['title']} ({path['level']}). Chapter {index + 1} of {len(chapters)}.",
    ]
    result = current.get("practice", {}).get("correct")
    if result is None:
        result = current.get("diagnostic", {}).get("correct")
    if result is False:
        parts.append(
            "Start from first principles. Draw a concrete comparison, explain the likely confusion and then check it with a new example."
        )
    elif result is True:
        parts.append(
            "Keep the recap short. Challenge the learner to transfer the idea to a less familiar situation."
        )
    if index:
        parts.append(f"Build on the preceding idea: {chapters[index - 1]['objective']}")
    if index + 1 < len(chapters):
        parts.append(f"Leave this topic for the next lesson: {chapters[index + 1]['title']}")
    return Generation(topic="\n".join(parts), **settings.model_dump())


def install_paths(app, service, env, auth, queue_generation):
    def require_paid():
        if env.get("CHALK_ENABLE_PAID") != "1":
            raise HTTPException(403, "New provider requests are disabled.")

    @app.post("/v1/paths", status_code=202)
    def plan(request: PathRequest, key: Key, owner: str = Depends(auth)):
        require_paid()
        return service.call("createPath", owner=owner, key=key, **request.model_dump())

    @app.get("/v1/paths")
    def paths(cursor: str | None = None, owner: str = Depends(auth)):
        return service.call("paths", owner=owner, cursor=cursor)

    @app.get("/v1/paths/{path_id}")
    def path(path_id: str, owner: str = Depends(auth)):
        return service.call("path", owner=owner, id=path_id)

    @app.put("/v1/paths/{path_id}/chapters/{index}")
    def update(path_id: str, index: int, progress: Progress, owner: str = Depends(auth)):
        return service.call(
            "saveProgress", id=path_id, owner=owner, index=index, completed=progress.completed
        )

    @app.put("/v1/paths/{path_id}/chapters/{index}/check")
    def check(path_id: str, index: int, answer: Response, owner: str = Depends(auth)):
        return service.call(
            "answerCheck", owner=owner, id=path_id, index=index, **answer.model_dump()
        )

    @app.post("/v1/paths/{path_id}/chapters/{index}/generate", status_code=202)
    def generate(
        path_id: str, index: int, settings: ChapterSettings, key: Key, owner: str = Depends(auth)
    ):
        require_paid()
        row = service.call("path", owner=owner, id=path_id)
        brief = chapter_brief(row, index, settings)
        return queue_generation(brief, key, owner, chapter={"id": path_id, "index": index})

    @app.delete("/v1/paths/{path_id}", status_code=204)
    def remove(path_id: str, owner: str = Depends(auth)):
        service.call("deletePath", owner=owner, id=path_id)
