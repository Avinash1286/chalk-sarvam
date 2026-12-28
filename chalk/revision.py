"""Private flashcard outcomes. Study content is resolved again from its original source."""

from hashlib import sha256
from typing import Annotated, Literal

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from .accounts import Key

Grade = Literal["again", "known"]
Moment = Annotated[int, Field(ge=0, le=2**53 - 1)]


class Activity(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=False)


class SceneDeck(Activity):
    kind: Literal["scene"]


class Doubt(Activity):
    kind: Literal["doubt"]
    at_ms: Moment = Field(alias="atMs")


class Attempt(Activity):
    kind: Literal["identify", "sequence", "match", "predict", "teachback"]
    at_ms: Moment = Field(alias="atMs")
    result: Grade


class Practice(Activity):
    kind: Literal["practice"]
    at_ms: Moment = Field(alias="atMs")
    result: Grade
    concept: str = Field(pattern=r"^c[1-9][0-9]*$", max_length=32)


class Rating(Activity):
    attempts: int = Field(ge=0)
    result: Grade


Event = Annotated[SceneDeck | Doubt | Attempt | Practice, Field(discriminator="kind")]


def install_revision(app, service, auth):
    @app.get("/v1/revision")
    def revision(cursor: str | None = None, owner: str = Depends(auth)):
        return service.call("revision", owner=owner, cursor=cursor)

    @app.post("/v1/jobs/{job}/revision")
    def record(job: str, event: Event, key: Key, owner: str = Depends(auth)):
        return service.call(
            "recordActivity",
            id=job,
            owner=owner,
            key=sha256(key.encode()).hexdigest(),
            **event.model_dump(by_alias=True),
        )

    @app.put("/v1/revision/{card}")
    def review(card: str, rating: Rating, key: Key, owner: str = Depends(auth)):
        return service.call(
            "reviewCard",
            id=card,
            owner=owner,
            key=sha256(key.encode()).hexdigest(),
            **rating.model_dump(),
        )

    @app.delete("/v1/revision/{card}")
    def forget(card: str, owner: str = Depends(auth)):
        return service.call("forgetCard", id=card, owner=owner)
