"""Private Studio accounts for a single-machine gateway. No provider keys reach Studio."""

import argparse
import hashlib
import json
import re
import secrets
import time
from collections import deque
from getpass import getpass
from pathlib import Path
from threading import Lock

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr

from .control import settings

COOKIE = "chalk_session"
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
    def __init__(self, env):
        self.path = Path(env.get("CHALK_ACCOUNTS", ".local/accounts"))
        self.sessions = {}
        self.attempts = deque()
        self.lock = Lock()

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
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.sessions = {k: v for k, v in self.sessions.items() if v[0] > now}
            self.sessions.pop(request.cookies.get(COOKIE), None)
            self.sessions[token] = (now + LIFETIME, data["owner"], data["display_name"])
        response.set_cookie(
            COOKIE,
            token,
            max_age=LIFETIME,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
        )

    def user(self, request: Request):
        browser_write(request)
        with self.lock:
            record = self.sessions.get(request.cookies.get(COOKIE))
        if not record or record[0] <= time.monotonic():
            raise HTTPException(401, "Sign in to your Studio.")
        return {"id": record[1], "display_name": record[2]}

    def logout(self, request: Request, response: Response):
        browser_write(request)
        with self.lock:
            self.sessions.pop(request.cookies.get(COOKIE), None)
        for name in request.cookies:
            if name == COOKIE or name.startswith("chalk_"):
                response.delete_cookie(name)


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
