"""Opt-in integration checks for an idle, isolated, local Convex backend."""

import secrets
import time

from chalk.control import Control, ControlError, settings
from scripts.local_ports import require_isolated_backend


def expect(code, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ControlError as exc:
        assert exc.status == code, (exc.status, code)
        return
    raise AssertionError("Expected a rejected operation")


def check(gateway, worker):
    owner = secrets.token_hex(8)
    key = secrets.token_hex(10)
    expect(403, gateway.call, "claim", worker="wrong-role")
    expect(403, worker.call, "status", owner=owner, id="missing")
    source = gateway.upload(b"source", "application/octet-stream")
    request = dict(kind="render", key=key, owner=owner, source=source)
    job = gateway.call("create", **request)
    target = dict(id=job["id"], owner=owner)
    assert gateway.call("create", **request)["id"] == job["id"]
    expect(409, gateway.call, "create", **{**request, "kind": "generate"})
    expect(404, gateway.call, "status", id=job["id"], owner="different")

    def acquire():
        for _ in range(70):
            claim = worker.call("claim", worker="isolated-check")
            if claim:
                assert claim["id"] == job["id"], "Use an empty test queue."
                return {"id": claim["id"], "lease": claim["lease"]}
            time.sleep(0.25)
        raise AssertionError("Scheduled wake was not observed")

    claimed = acquire()
    worker.call("start", **claimed, totalSeconds=4)
    expect(404, gateway.call, "file", **target, index=-1)
    file = worker.upload(b"media", "video/mp2t")
    expect(409, worker.call, "segment", **claimed, index=1, duration=1, file=file)
    expect(409, worker.call, "segment", **claimed, index=0, duration=3, file={**file, "size": 1})
    for _ in range(2):
        worker.call("segment", **claimed, index=0, duration=3, file=file)
    assert gateway.call("status", **target)["segments"] == [3]
    assert b"".join(gateway.chunks(gateway.call("file", **target, index=0))) == b"media"
    print("Roles, idempotency, ownership, hashes and ordered publication passed.", flush=True)
    # Simulate worker loss after one segment. Do not shorten the production lease.
    for _ in range(70):
        if gateway.call("status", **target)["status"] == "queued":
            break
        time.sleep(1)
    replacement = acquire()
    assert replacement != claimed
    expect(409, worker.call, "heartbeat", **claimed)
    state = gateway.call("status", **target)
    assert state["segments"] == [3] and state["attempt"] == 2
    worker.call("heartbeat", **replacement)
    gateway.call("cancel", **target)
    expect(409, worker.call, "heartbeat", **replacement)
    expect(404, gateway.call, "file", **target, index=0)
    print("Lease replacement retained the segment. Cancellation revoked read and write access.")


if __name__ == "__main__":
    env = settings()
    require_isolated_backend(env)
    gateway = Control(env, "gateway")
    worker = Control(env, "worker")
    try:
        check(gateway, worker)
    finally:
        worker.close()
        gateway.close()
