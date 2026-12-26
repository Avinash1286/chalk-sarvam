"""Private local accounts and shared, revocable Studio sessions."""

import argparse
import hashlib
import json
import re
import secrets
import time
from collections import deque
from getpass import getpass
from itertools import batched
from pathlib import Path
from threading import Lock
from typing import Annotated

from fastapi import Header, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr

from .control import settings

COOKIE = "chalk_session"
Key = Annotated[
    str,
    Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9._:-]+$"),
]
LIFETIME = 12 * 60 * 60
NAME = r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,47}"


class SignIn(BaseModel):
    username: str = Field(pattern=f"^{NAME}$")
    password: SecretStr = Field(max_length=256)


def _hash(password, salt):
    return hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=3, maxmem=64 << 20
    ).hex()


def provision(directory: Path, username: str, password: str, *, cli_token=None):
    if not re.fullmatch(NAME, username) or not 12 <= len(password) <= 256:
        raise ValueError("Use a simple username and a password of 12 to 256 characters.")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    salt = secrets.token_hex(16)
    data = {
        "owner": hashlib.sha256(cli_token.encode()).hexdigest()
        if cli_token
        else secrets.token_hex(32),
        "display_name": username,
        "salt": salt,
        "hash": _hash(password, salt),
    }
    path = directory / ("account-" + username.lower() + ".json")
    with path.open("x", encoding="utf8") as f:
        path.chmod(0o600)
        json.dump(data, f)


def browser_write(request: Request):
    if request.method in ("GET", "HEAD"):
        return
    # A custom request header requires preflight. This same-origin gateway grants no CORS.
    if request.headers.get("x-chalk-request") != "studio-v1" or (
        request.headers.get("origin", str(request.base_url).rstrip("/"))
        != str(request.base_url).rstrip("/")
    ):
        raise HTTPException(403, "Open Studio on the same site and try again.")


class Accounts:
    def __init__(self, env, service, *, realm="local"):
        self.path = Path(env.get("CHALK_ACCOUNTS", ".local/accounts"))
        self.service = service
        self.realm = realm
        self.prefix = "" if realm == "local" else "__Host-"
        self.cookie = self.prefix + COOKIE
        self.attempts = deque()
        self.lock = Lock()

    def digest(self, token):
        # Separate local, hosted, and distinct user pools even on the same backend.
        return hashlib.sha256(f"{self.realm}\0{token}".encode()).hexdigest()

    def issue(self, kind, **scope):
        token = secrets.token_urlsafe(32)
        self.service.call("issueSession", kind=kind, digest=self.digest(token), **scope)
        return token

    def lookup(self, token, kind):
        if not token:
            return None
        operation = "consumeSession" if kind in ("ticket", "login") else "session"
        return self.service.call(operation, digest=self.digest(token), kind=kind)

    def viewer_cookie(self, job):
        return self.prefix + "chalk_" + job

    def login(self, request: Request, response: Response, credentials: SignIn):
        browser_write(request)
        now = time.monotonic()
        with self.lock:
            while self.attempts and self.attempts[0] < now - 60:
                self.attempts.popleft()
            if len(self.attempts) >= 12:
                raise HTTPException(429, "Wait a minute before trying again.")
            self.attempts.append(now)
        path = self.path / ("account-" + credentials.username.lower() + ".json")
        try:
            data = json.loads(path.read_bytes())
        except FileNotFoundError:
            data = {"salt": secrets.token_hex(16), "hash": ""}
        if not secrets.compare_digest(
            _hash(credentials.password.get_secret_value(), data["salt"]), data["hash"]
        ):
            raise HTTPException(401, "Check your username and password.")
        self.sign_in(request, response, data["owner"], data["display_name"])

    def sign_in(self, request, response, owner, name):
        previous = request.cookies.get(self.cookie)
        rotation = {"previous": self.digest(previous)} if previous else {}
        token = self.issue("studio", owner=owner, name=name, **rotation)
        response.set_cookie(
            self.cookie,
            token,
            max_age=LIFETIME,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
        )

    def user(self, request: Request):
        browser_write(request)
        record = self.lookup(request.cookies.get(self.cookie), "studio")
        if not record:
            raise HTTPException(401, "Sign in to your Studio.")
        return {"id": record["owner"], "display_name": record["name"]}

    def logout(self, request: Request, response: Response):
        browser_write(request)
        digests = []
        for name, value in request.cookies.items():
            if name.startswith(self.prefix + "chalk_"):
                digests.append(self.digest(value))
                response.delete_cookie(name, secure=request.url.scheme == "https", httponly=True)
        for batch in batched(digests, 64):
            self.service.call("revokeSessions", digests=list(batch))


def main():
    parser = argparse.ArgumentParser(description="Create a private Studio sign-in.")
    parser.add_argument("username")
    parser.add_argument(
        "--link-cli", action="store_true", help="Grant access to the main CLI library."
    )
    args = parser.parse_args()
    password = getpass("New password (12+ characters): ")
    if password != getpass("Repeat password: "):
        parser.error("Passwords do not match.")
    env = settings()
    try:
        provision(
            Path(env.get("CHALK_ACCOUNTS", ".local/accounts")),
            args.username,
            password,
            cli_token=env["CHALK_API_TOKEN"] if args.link_cli else None,
        )
    except FileExistsError:
        parser.error("That username already exists.")
    except ValueError as exc:
        parser.error(str(exc))
    print("Studio account created.")


if __name__ == "__main__":
    main()
