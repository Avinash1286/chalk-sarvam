"""Owner-only lesson context. Convex returns only the visible projection."""

from .control import Control


def context_at(service: Control, owner: str, job: str, at_ms: int) -> dict:
    return service.call("context", owner=owner, id=job, atMs=at_ms)
