"""Private, opt-in review schedule. Only the authenticated learner can change it."""

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field, StrictInt


class ReviewTimes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    minute: StrictInt = Field(ge=0, lt=1440)
    timezone: str = Field(max_length=80, pattern=r"^[-A-Za-z0-9_+]+(?:/[-A-Za-z0-9_+]+)*$")
    slots: list[StrictInt] = Field(min_length=31, max_length=31)


def install_briefing(app, service, auth, check):
    @app.get("/v1/briefing")
    def read(owner: str = Depends(auth)):
        check()
        return service.call("briefing", owner=owner)

    @app.put("/v1/briefing")
    def enable(times: ReviewTimes, owner: str = Depends(auth)):
        check()
        return service.call("enableBriefing", owner=owner, **times.model_dump())

    @app.delete("/v1/briefing")
    def pause(owner: str = Depends(auth)):
        check()
        return service.call("pauseBriefing", owner=owner)
