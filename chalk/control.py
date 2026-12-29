"""Server-only Convex HTTP client. Storage URLs never cross the gateway."""

import base64
import hashlib
import os
import time
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from dotenv import dotenv_values

MAX_FILE = 256 * 1024 * 1024
_RETRYABLE = frozenset(
    {
        "status",
        "context",
        "file",
        "heartbeat",
        "start",
        "playable",
        "segment",
        "create",
        "paths",
        "path",
        "createPath",
        "retryChapter",
        "finishPath",
    }
)


def settings() -> dict[str, str]:
    file = dotenv_values(Path(".env.stage4"), interpolate=False, encoding="utf-8-sig")
    return {**{k: v for k, v in file.items() if v}, **os.environ}


class ControlError(Exception):
    def __init__(self, status=503):
        super().__init__("Storage or job coordinator unavailable")
        self.status = status


def origin(url: str):
    parts = urlsplit(url)
    if (
        not parts.hostname
        or parts.username
        or parts.password
        or (
            parts.scheme != "https"
            and not (parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1", "::1"})
        )
    ):
        raise ValueError("Expected an HTTPS or local Convex address.")
    return parts.scheme, parts.hostname, parts.port


def sha(data: bytes) -> str:
    return base64.b64encode(hashlib.sha256(data).digest()).decode("ascii")


class Control:
    """Only idempotent operations can be retried after a missing response."""

    def __init__(self, env: dict[str, str], role: str, *, transport=None):
        self.site = env["CHALK_CONVEX_SITE"].rstrip("/")
        origin(self.site)
        self.storage = origin(env["CHALK_CONVEX_URL"])
        self.secret = env[f"CHALK_{role.upper()}_SECRET"]
        if len(self.secret) < 32:
            raise ValueError("Configure a separate 32+ character service secret per role.")
        self.client = httpx.Client(
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(45, connect=5),
        )

    def close(self):
        self.client.close()

    def call(self, op, **body):
        attempts = 3 if op in _RETRYABLE else 1
        for attempt in range(attempts):
            try:
                response = self.client.post(
                    f"{self.site}/internal/{op}",
                    json=body,
                    headers={"Authorization": f"Bearer {self.secret}"},
                    timeout=9,
                )
                if response.status_code == 200:
                    return response.json()
                if response.status_code < 500:
                    raise ControlError(response.status_code)
            except (httpx.HTTPError, ValueError):
                pass
            if attempt + 1 < attempts:
                time.sleep(0.15 * (attempt + 1))
        raise ControlError()

    def _check(self, url):
        try:
            if origin(url) == self.storage:
                return
        except (ValueError, TypeError):
            pass
        raise ControlError(502)

    def upload(self, data: bytes, mime: str):
        if not 0 < len(data) <= MAX_FILE:
            raise ControlError(413)
        url = self.call("upload")["url"]
        self._check(url)
        checksum = sha(data)
        try:
            reply = self.client.post(
                url,
                content=data,
                headers={
                    "Content-Type": mime,
                    "Digest": "sha-256=" + checksum,
                },
            )
            reply.raise_for_status()
            return {"size": len(data), "sha256": checksum, "storageId": reply.json()["storageId"]}
        except (httpx.HTTPError, KeyError, ValueError):
            raise ControlError() from None

    def chunks(self, ref: dict) -> Iterator[bytes]:
        """A consumer must discard the temporary file on any exception."""
        self._check(ref["url"])
        if not 0 < ref["size"] <= MAX_FILE:
            raise ControlError(502)
        total = 0
        digest = hashlib.sha256()
        try:
            with self.client.stream(
                "GET", ref["url"], headers={"Accept-Encoding": "identity"}
            ) as response:
                if response.status_code != 200:
                    raise ControlError(502)
                for chunk in response.iter_bytes(256 * 1024):
                    total += len(chunk)
                    if total > ref["size"]:
                        raise ControlError(502)
                    digest.update(chunk)
                    yield chunk
        except httpx.HTTPError:
            raise ControlError() from None
        if total != ref["size"] or base64.b64encode(digest.digest()).decode() != ref["sha256"]:
            raise ControlError(502)
