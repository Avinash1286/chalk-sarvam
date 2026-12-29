"""Run against an empty local Convex queue with no worker polling it."""

import secrets
import time
from contextlib import ExitStack

from chalk.control import Control, settings
from scripts.check_control import expect
from scripts.local_ports import require_isolated_backend


def acquire(worker, job):
    for _ in range(50):
        claim = worker.call("claim", worker="library-check")
        if claim:
            assert claim["id"] == job, "Use an empty test queue."
            return {"id": job, "lease": claim["lease"]}, claim["source"]
        time.sleep(0.2)
    raise AssertionError("Scheduled job did not wake.")


def wait_for_deletion(gateway, ref):
    # Read the original private URL directly to distinguish physical deletion
    # from the immediate revocation of file access through the API.
    gateway._check(ref["url"])
    for _ in range(50):
        code = gateway.client.get(ref["url"]).status_code
        if code == 404:
            return
        time.sleep(0.2)
    raise AssertionError("File still available after scheduled cleanup.")


def check(gateway, worker):
    owner, other = secrets.token_hex(16), secrets.token_hex(16)
    options = dict(seconds=60, pace="normal", quality="high", voice="aparna_en_edtech")
    expect(403, worker.call, "library", owner=owner, cursor=None)
    expect(403, worker.call, "preferences", owner=owner)
    expect(403, worker.call, "savePreferences", owner=owner, revision=0, **options)
    assert gateway.call("preferences", owner=owner) is None
    saved = gateway.call("savePreferences", owner=owner, revision=0, **options)
    assert saved == dict(revision=1, **options)
    expect(409, gateway.call, "savePreferences", owner=owner, revision=0, **options)
    changed = gateway.call(
        "savePreferences",
        owner=owner,
        **{**saved, "pace": "slow", "language": "hi-IN", "voice": "ishita_hi_edtech"},
    )
    assert changed["revision"] == 2 and changed["pace"] == "slow"
    assert gateway.call("preferences", owner=owner) == changed
    assert changed["language"] == "hi-IN"
    # An older client sending the original preferences must clear the new language.
    gateway.call("savePreferences", owner=owner, revision=2, **options)
    assert gateway.call("preferences", owner=owner) == dict(revision=3, **options)
    assert gateway.call("preferences", owner=other) is None
    print("Preference revisions and gateway-only access passed.", flush=True)

    with ExitStack() as cleanup:
        details = dict(topic="A lesson on momentum", **options)

        def create(key, kind="render"):
            source = gateway.upload(key.encode(), "application/octet-stream")
            args = dict(owner=owner, key=key, kind=kind, source=source, details=details)
            job = gateway.call("create", **args)
            cleanup.callback(gateway.call, "cancel", id=job["id"], owner=owner)
            return job["id"], args

        job, initial = create("first")
        expect(403, gateway.call, "retention", id=job)
        assert worker.call("retention", id=job) is None
        target = dict(id=job, owner=owner)
        lease, source = acquire(worker, job)
        title = "Momentum"
        start = dict(totalSeconds=18, title=title, sceneEnds=[9, 18])
        expect(400, worker.call, "start", **lease, totalSeconds=18, sceneEnds=[12, 8, 18])
        worker.call("start", **lease, **start)
        segment = worker.upload(b"begin", "video/mp2t")
        worker.call("segment", **lease, index=0, duration=1, file=segment)
        worker.call("fail", **lease, error="render_failed")
        expect(404, gateway.call, "cancel", owner=other, id=job)
        expect(404, gateway.call, "resume", owner=other, id=job, key="again")
        expect(403, worker.call, "resume", **target, key="again")
        retry = gateway.call("resume", **target, key="again")
        assert retry == {"id": job, "status": "queued"}
        assert gateway.call("resume", **target, key="again") == retry
        expect(409, gateway.call, "resume", **target, key="conflict")
        replacement, _ = acquire(worker, job)
        expect(409, worker.call, "heartbeat", **lease)
        assert gateway.call("resume", **target, key="again")["status"] == "running"
        row = gateway.call("status", **target)
        assert row["attempt"] == 2 and row["segments"] == [1] and row["error"] is None
        assert row["title"] == title and row["sceneEnds"] == [9, 18]
        # Older jobs omit model on creation. Readback preserves their original planner.
        assert row["details"] == {**details, "model": "sarvam-105b"}
        assert row["kind"] == "render"
        assert not {"lease", "worker", "owner", "key", "source"}.intersection(row)
        worker.call("start", **replacement, **start)
        # More than one cleanup batch. Check both the first and last segment.
        for i in range(1, 18):
            file = worker.upload(bytes([i]), "video/mp2t")
            worker.call("segment", **replacement, index=i, duration=1, file=file)
        worker.call("finish", **replacement, file=worker.upload(b"final", "video/mp4"))
        refs = [source, *(gateway.call("file", **target, index=i) for i in [0, 17, -1])]
        assert all(b"".join(gateway.chunks(ref)) for ref in refs)
        assert gateway.call("library", owner=owner, cursor=None)["items"] == [
            gateway.call("status", **target)
        ]
        gateway.call("cancel", **target)
        gateway.call("cancel", **target)
        expect(409, gateway.call, "create", **initial)
        expect(409, gateway.call, "resume", **target, key="again")
        expect(404, gateway.call, "file", **target, index=0)
        deleted = gateway.call("status", **target)
        assert deleted["status"] == "cancelled" and deleted["segments"] == []
        assert deleted["title"] is None and deleted["details"] is None and not deleted["sceneEnds"]
        for ref in refs:
            wait_for_deletion(gateway, ref)
        print("Safe resume, worker fencing and multi-batch deletion passed.", flush=True)

        paid, _ = create("paid", "generate")
        assert worker.call("retention", id=paid) is None
        lease, original = acquire(worker, paid)
        recovered = dict(
            id=paid,
            title=title,
            sourceSha256=original["sha256"],
            checkpoint=worker.upload(b"recovered assets", "application/zip"),
        )
        expect(403, gateway.call, "restore", **recovered)
        expect(409, worker.call, "restore", **recovered)
        # A measured timeline and even a complete preview are insufficient
        # evidence for re-running a paid job or publishing the final movie.
        worker.call("start", **lease, **start)
        early = worker.upload(b"early", "video/mp2t")
        worker.call("segment", **lease, index=0, duration=18, file=early)
        movie = worker.upload(b"movie", "video/mp4")
        expect(409, worker.call, "finish", **lease, file=movie)
        worker.call("fail", **lease, error="generation_failed")
        partial = gateway.call("status", owner=owner, id=paid)
        assert not partial["canResume"] and not partial["assetsReady"]
        expect(409, worker.call, "restore", **{**recovered, "title": "Changed"})
        expect(409, worker.call, "restore", **{**recovered, "sourceSha256": "mismatch"})
        expect(409, gateway.call, "resume", owner=owner, id=paid, key="new-request")
        worker.call("restore", **recovered)
        expect(409, worker.call, "restore", **recovered)
        restored = gateway.call("status", owner=owner, id=paid)
        assert restored["canResume"] and restored["assetsReady"] and restored["title"] == title
        assert restored["status"] == "failed" and worker.call("claim", worker="idle") is None
        expect(404, gateway.call, "resume", owner=other, id=paid, key="restore")
        gateway.call("resume", owner=owner, id=paid, key="restore")
        retry, checkpoint = acquire(worker, paid)
        assert b"".join(worker.chunks(checkpoint)) == b"recovered assets"
        worker.call("fail", **retry, error="source_invalid")
        invalid = gateway.call("status", owner=owner, id=paid)
        # The archive still exists, but verification explicitly forbids replay.
        assert invalid["assetsReady"] and not invalid["canResume"]
        expect(409, gateway.call, "resume", owner=owner, id=paid, key="invalid")
        expect(409, worker.call, "restore", **recovered)
        print("Worker-only recovery and owner-approved resume passed.", flush=True)
        ready, _ = create("paid-ready", "generate")
        lease, _ = acquire(worker, ready)
        committed = worker.upload(b"completed inputs", "application/zip")
        worker.call("start", **lease, **start, checkpoint=committed)
        worker.call("start", **lease, **start, checkpoint=committed)
        worker.call("fail", **lease, error="render_failed")
        assert gateway.call("status", owner=owner, id=ready)["canResume"]
        gateway.call("resume", owner=owner, id=ready, key="render-only")
        replay, bundle = acquire(worker, ready)
        assert b"".join(worker.chunks(bundle)) == b"completed inputs"
        expect(404, gateway.call, "file", owner=owner, id=ready, index=-4)
        worker.call(
            "segment", **replay, index=0, duration=18, file=worker.upload(b"segment", "video/mp2t")
        )
        worker.call(
            "finish",
            **replay,
            file=worker.upload(b"mp4", "video/mp4"),
            poster=worker.upload(b"thumbnail", "image/jpeg"),
        )
        expected = gateway.call("file", owner=owner, id=ready, index=-3)
        completed = worker.call("retention", id=ready)
        assert completed == dict(id=ready, status="complete", updatedAt=completed["updatedAt"])
        assert completed["updatedAt"] > 0
        assert b"".join(gateway.chunks(expected)) == b"thumbnail"
        expect(404, gateway.call, "file", owner=other, id=ready, index=-3)
        gateway.call("cancel", owner=owner, id=ready)
        assert worker.call("retention", id=ready)["status"] == "cancelled"
        wait_for_deletion(gateway, bundle)
        wait_for_deletion(gateway, expected)
        ids = [paid, *(create(f"test-{i}")[0] for i in range(24))]
        assert gateway.call("library", owner=other, cursor=None) == {"items": [], "cursor": None}
        first = gateway.call("library", owner=owner, cursor=None)
        assert first["cursor"]
        second = gateway.call("library", owner=owner, cursor=first["cursor"])
        assert second["cursor"] is None
        assert [r["id"] for r in first["items"] + second["items"]] == ids[::-1]
    assert gateway.call("library", owner=owner, cursor=None) == {"items": [], "cursor": None}
    print("Generation retry prevention, owner isolation, ordering and pagination passed.")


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
