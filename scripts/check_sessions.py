"""Exercise session rotation and one-use credentials on an isolated local Convex queue."""

import argparse
import asyncio
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import AsyncExitStack, ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

import httpx

from chalk.accounts import COOKIE, provision
from chalk.control import Control, settings
from chalk.gateway import create_app
from scripts.check_control import expect


async def check_restart(env):
    """Throw away the entire gateway, then rotate and revoke the original cookie."""
    base = "https://studio.test"
    write = {"Origin": base, "X-Chalk-Request": "studio-v1"}
    credentials = dict(username="Learner", password=secrets.token_urlsafe(32))
    with TemporaryDirectory() as folder:
        provision(Path(folder), **credentials)
        local = {**env, "CHALK_ACCOUNTS": folder, "CHALK_ENABLE_PAID": "0"}

        async def boot(context):
            app = create_app(local)
            await context.enter_async_context(app.router.lifespan_context(app))
            client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base)
            return await context.enter_async_context(client)

        async with AsyncExitStack() as first:
            client = await boot(first)
            (await client.post("/v1/session", json=credentials, headers=write)).raise_for_status()
            original = client.cookies[COOKIE]
            user = (await client.get("/v1/session")).json()["user"]
        async with AsyncExitStack() as restart:
            a, b = await boot(restart), await boot(restart)
            a.cookies.set(COOKIE, original, domain="studio.test", path="/")
            assert (await a.get("/v1/session")).json()["user"] == user
            (await a.post("/v1/session", json=credentials, headers=write)).raise_for_status()
            b.cookies.set(COOKIE, original, domain="studio.test", path="/")
            assert (await b.get("/v1/session")).status_code == 401
            b.cookies.update(a.cookies)
            assert (await b.get("/v1/session")).json()["user"] == user
            (await b.delete("/v1/session", headers=write)).raise_for_status()
            assert (await a.get("/v1/session")).status_code == 401
    print("Studio survived a gateway restart. Rotation and logout propagated to both replicas.")


def check(gateway, peer, worker, *, expiry):
    with ExitStack() as cleanup:
        owner = secrets.token_hex(32)
        identity = dict(owner=owner, name="Learner")
        source = gateway.upload(b"session check", "application/octet-stream")
        job = gateway.call("create", kind="render", key="access", owner=owner, source=source)["id"]
        cleanup.callback(gateway.call, "cancel", id=job, owner=owner)
        scope = dict(owner=owner, job=job)
        studio, other, login, ticket, viewer, pending = digests = [
            secrets.token_hex(32) for _ in range(6)
        ]
        cleanup.callback(gateway.call, "revokeSessions", digests=digests)
        issue = "issueSession"
        consume = "consumeSession"
        revoke = "revokeSessions"

        # Distributed gateways may share these privileges. The worker never may.
        for op in (issue, consume, revoke, "session"):
            expect(403, worker.call, op)
        for invalid in (
            dict(kind="login", digest="A" * 64),
            dict(kind="login", digest=login, owner=owner),
            dict(kind="ticket", digest=ticket, **identity),
            dict(kind="viewer", digest=viewer, previous=studio, **scope),
            dict(kind="studio", digest=studio, **scope),
        ):
            expect(400, gateway.call, issue, **invalid)
        expect(404, gateway.call, issue, kind="ticket", digest=ticket, job=job, owner="another")

        assert gateway.call(issue, kind="studio", digest=studio, **identity)
        assert peer.call("session", kind="studio", digest=studio) == identity
        assert peer.call("session", kind="viewer", digest=studio) is None
        assert peer.call(consume, kind="login", digest=studio) is None
        assert gateway.call(issue, kind="login", digest=login)
        expect(409, peer.call, issue, kind="studio", digest=login, previous=studio, **identity)
        assert gateway.call("session", kind="studio", digest=studio) == identity
        assert peer.call(issue, kind="studio", digest=other, previous=studio, **identity)
        assert gateway.call("session", kind="studio", digest=studio) is None
        assert gateway.call("session", kind="studio", digest=other) == identity

        assert gateway.call(issue, kind="ticket", digest=ticket, **scope)
        assert peer.call(consume, kind="login", digest=ticket) is None
        assert gateway.call(consume, kind="ticket", digest=login) is None
        for kind, digest, expected in (("login", login, {"ok": True}), ("ticket", ticket, scope)):
            barrier = Barrier(2, timeout=10)

            def redeem(client, kind=kind, digest=digest, barrier=barrier):
                barrier.wait()
                return client.call(consume, kind=kind, digest=digest)

            with ThreadPoolExecutor(max_workers=2) as pool:
                responses = list(pool.map(redeem, (gateway, peer)))
            assert responses.count(expected) == 1 and responses.count(None) == 1
            assert gateway.call(consume, kind=kind, digest=digest) is None

        assert gateway.call(issue, kind="viewer", digest=viewer, **scope)
        assert peer.call("session", kind="viewer", digest=viewer) == scope
        assert peer.call("session", kind="studio", digest=viewer) is None
        expect(400, gateway.call, revoke, digests=[viewer] * 65)
        expect(400, gateway.call, revoke, digests=[viewer, "invalid"])
        assert peer.call("session", kind="viewer", digest=viewer) == scope
        print(
            "Cross-gateway access, rotation, role checks and concurrent redemption passed.",
            flush=True,
        )

        if expiry:
            assert gateway.call(issue, kind="ticket", digest=pending, **scope)
            time.sleep(61)
            assert peer.call(consume, kind="ticket", digest=pending) is None
            assert peer.call("session", kind="viewer", digest=viewer) == scope
            print("Real one-minute ticket expiry passed.", flush=True)
            pending = secrets.token_hex(32)
            digests.append(pending)

        assert gateway.call(issue, kind="ticket", digest=pending, **scope)
        gateway.call("cancel", id=job, owner=owner)
        assert peer.call("session", kind="viewer", digest=viewer) is None
        assert peer.call(consume, kind="ticket", digest=pending) is None
        expect(404, peer.call, issue, kind="viewer", digest=secrets.token_hex(32), **scope)
        for _ in range(2):
            assert gateway.call(revoke, digests=[viewer, other, other])
            assert peer.call("session", kind="studio", digest=other) is None
        print("Cancellation, revocation and replay checks passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expiry", action="store_true", help="Also wait for real ticket expiry.")
    options = parser.parse_args()
    env = settings()
    if (
        env.get("CHALK_CONVEX_SITE") != "http://127.0.0.1:3291"
        or env.get("CHALK_CONVEX_URL") != "http://127.0.0.1:3290"
    ):
        raise SystemExit("Expected an isolated local backend.")
    asyncio.run(check_restart(env))
    with ExitStack() as stack:
        controls = [Control(env, role) for role in ("gateway", "gateway", "worker")]
        for client in controls:
            stack.callback(client.close)
        check(*controls, expiry=options.expiry)
