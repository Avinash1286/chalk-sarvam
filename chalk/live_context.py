"""Owner-only lesson context. Convex returns only the visible projection."""

from .control import Control


def context_at(service: Control, owner: str, job: str, at_ms: int, *, teach_back=False) -> dict:
    extra = {"teachBack": True} if teach_back else {}
    return service.call("context", owner=owner, id=job, atMs=at_ms, **extra)
