"""Managed sign-in. Only an opaque, revocable Chalk session leaves the callback."""

import base64
import hashlib
import re
import secrets
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse

from .accounts import Accounts

LOGIN = "__Host-chalk_login"
CALLBACK = "/v1/auth/callback"


class Cognito:
    @classmethod
    def configured(cls, env):
        mode = env.get("CHALK_AUTH_MODE", "local")
        if mode == "local" and not any(
            v
            for k, v in env.items()
            if k.startswith("CHALK_COGNITO_") or k == "CHALK_PUBLIC_ORIGIN"
        ):
            return None
        if mode != "cognito":
            raise ValueError("Set CHALK_AUTH_MODE=cognito for hosted sign-in.")
        return cls(env)

    def __init__(self, env):
        self.origin = env.get("CHALK_PUBLIC_ORIGIN", "")
        self.client_id = env.get("CHALK_COGNITO_CLIENT_ID", "")
        self.group = env.get("CHALK_COGNITO_GROUP", "").strip()
        pool = env.get("CHALK_COGNITO_POOL_ID", "")
        prefix = env.get("CHALK_COGNITO_PREFIX", "")
        if not (
            re.fullmatch(r"https://[a-z0-9][a-z0-9.-]*[a-z0-9](:[0-9]{1,5})?", self.origin)
            and re.fullmatch(r"[a-z0-9-]+_[A-Za-z0-9]+", pool)
            and re.fullmatch(r"[a-z0-9-]{1,63}", prefix)
            and re.fullmatch(r"[A-Za-z0-9]+", self.client_id)
            and self.group
        ):
            raise ValueError(
                "Check the HTTPS Studio origin, Cognito pool, prefix, client and group."
            )
        region = pool.split("_")[0]
        self.domain = f"https://{prefix}.auth.{region}.amazoncognito.com"
        self.issuer = f"https://cognito-idp.{region}.amazonaws.com/{pool}"
        self.realm = f"{self.origin}|{self.issuer}|{self.client_id}|{self.group}"
        self.keys = jwt.PyJWKClient(self.issuer + "/.well-known/jwks.json", timeout=5)

    def start(self, accounts: Accounts):
        verifier = secrets.token_urlsafe(48)
        state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        cookie = ".".join((verifier, state, nonce))
        # Only the hash is persisted. The verifier never travels in a redirect.
        accounts.service.call("issueSession", digest=accounts.digest(cookie), kind="login")
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        query = urlencode(
            dict(
                client_id=self.client_id,
                response_type="code",
                scope="openid",
                redirect_uri=self.origin + CALLBACK,
                state=state,
                nonce=nonce,
                prompt="login",
                code_challenge_method="S256",
                code_challenge=challenge.rstrip(b"=").decode(),
            )
        )
        response = RedirectResponse(self.domain + "/oauth2/authorize?" + query, status_code=303)
        response.set_cookie(LOGIN, cookie, httponly=True, secure=True, samesite="lax", max_age=300)
        return response

    def identify(self, code: str, verifier: str, nonce: str):
        # A single exchange. A lost response requires a new sign-in, never a code replay.
        result = httpx.post(
            self.domain + "/oauth2/token",
            data=dict(
                grant_type="authorization_code",
                code=code,
                code_verifier=verifier,
                redirect_uri=self.origin + CALLBACK,
                client_id=self.client_id,
            ),
            trust_env=False,
            timeout=10,
            follow_redirects=False,
        )
        result.raise_for_status()
        token = result.json()["id_token"]
        if not isinstance(token, str):
            raise ValueError("Invalid identity response.")
        key = self.keys.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            issuer=self.issuer,
            audience=self.client_id,
            options={
                "require": ["exp", "iat", "sub", "nonce", "token_use"],
                "strict_aud": True,
            },
        )
        if claims["token_use"] != "id" or claims["nonce"] != nonce or not claims["sub"]:
            raise ValueError("Invalid identity.")
        groups = claims.get("cognito:groups")
        if not isinstance(groups, list) or self.group not in groups:
            return None
        # Display names can change. Identity and library ownership never depend on them.
        owner = hashlib.sha256(f"{self.issuer}\0{claims['sub']}".encode()).hexdigest()
        name = claims.get("preferred_username") or claims.get("cognito:username")
        return owner, name.strip()[:100] if isinstance(name, str) and name.strip() else "Learner"

    def callback(self, request: Request, accounts: Accounts):
        def finish(status):
            reply = RedirectResponse("/?signin=" + status, status_code=303)
            reply.delete_cookie(LOGIN, secure=True, httponly=True, samesite="lax")
            return reply

        cookie = request.cookies.get(LOGIN, "")
        parts = cookie.split(".")
        query = request.query_params
        if len(parts) != 3 or query.getlist("state") != [parts[1]]:
            return finish("failed")
        if not accounts.lookup(cookie, "login"):
            return finish("failed")
        if "error" in query or len(query.getlist("code")) != 1 or not query["code"]:
            return finish("failed")
        try:
            identity = self.identify(query["code"], parts[0], parts[2])
        except (jwt.PyJWTError, httpx.HTTPError, KeyError, ValueError, TypeError):
            return finish("failed")
        if not identity:
            return finish("denied")
        reply = finish("success")
        accounts.sign_in(request, reply, *identity)
        return reply

    def install(self, app: FastAPI, accounts: Accounts):
        @app.get("/v1/auth/start")
        def start():
            return self.start(accounts)

        @app.get(CALLBACK, include_in_schema=False)
        def callback(request: Request):
            return self.callback(request, accounts)

        @app.get("/v1/auth/logout")
        def logout():
            query = urlencode(dict(client_id=self.client_id, logout_uri=self.origin + "/"))
            return RedirectResponse(self.domain + "/logout?" + query, status_code=303)
