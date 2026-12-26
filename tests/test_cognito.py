"""Real signed ID tokens with the provider and Convex HTTP boundaries kept offline."""

import base64
import hashlib
import json
import time
from contextlib import AsyncExitStack
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from chalk.cognito import CALLBACK, LOGIN, Cognito
from chalk.control import Control
from chalk.gateway import create_app

ORIGIN = "https://studio.example.org"
HOSTED = {
    "CHALK_AUTH_MODE": "cognito",
    "CHALK_PUBLIC_ORIGIN": ORIGIN,
    "CHALK_COGNITO_POOL_ID": "us-east-1_TestPool",
    "CHALK_COGNITO_CLIENT_ID": "appclient",
    "CHALK_COGNITO_PREFIX": "chalk-test",
    "CHALK_COGNITO_GROUP": "chalk-studio",
    "CHALK_CONVEX_SITE": "https://control.invalid",
    "CHALK_CONVEX_URL": "https://files.invalid",
    "CHALK_GATEWAY_SECRET": "g" * 40,
    "CHALK_API_TOKEN": "a" * 40,
}
ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_TestPool"
DOMAIN = "https://chalk-test.auth.us-east-1.amazoncognito.com"
STUDIO = "__Host-chalk_session"
pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
async def gateways(session_store, anyio_backend):
    def send(request):
        op = request.url.path.split("/")[-1]
        if op == "preferences":
            return httpx.Response(200, content=b"null")
        return session_store(op, json.loads(request.content))

    async with AsyncExitStack() as stack:
        clients = []
        for _ in range(2):
            service = Control(HOSTED, "gateway", transport=httpx.MockTransport(send))
            app = create_app(HOSTED, control=service)
            await stack.enter_async_context(app.router.lifespan_context(app))
            client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN)
            clients.append(await stack.enter_async_context(client))
        yield clients


@pytest.fixture
def provider(monkeypatch, signing_key):
    changes, exchanges = {}, []
    public_key = jwt.algorithms.RSAAlgorithm.to_jwk(signing_key.public_key(), as_dict=True)

    def keys(client):
        assert client.uri == ISSUER + "/.well-known/jwks.json"
        return {"keys": [dict(public_key, kid="test", alg="RS256", use="sig")]}

    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", keys)

    def exchange(url, *, data, **kwargs):
        exchanges.append(data)
        assert url == DOMAIN + "/oauth2/token"
        assert data["redirect_uri"] == ORIGIN + CALLBACK
        assert data["grant_type"] == "authorization_code"
        assert data["client_id"] == "appclient"
        assert data["code"] == "one-use"
        assert not kwargs["follow_redirects"]
        claims = {
            "token_use": "id",
            "iss": ISSUER,
            "aud": "appclient",
            "iat": int(time.time()),
            "exp": int(time.time()) + 300,
            "sub": "identity1",
            "cognito:username": "Learner",
            "cognito:groups": ["chalk-studio"],
            **changes,
        }
        token = jwt.encode(claims, signing_key, algorithm="RS256", headers={"kid": "test"})
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"id_token": token, "refresh_token": "must-stay-private"},
        )

    monkeypatch.setattr(httpx, "post", exchange)
    return changes, exchanges


async def start(client, changes):
    response = await client.get("/v1/auth/start")
    assert response.status_code == 303
    assert response.headers["location"].startswith(DOMAIN + "/oauth2/authorize?")
    assert all(
        s in response.headers["set-cookie"].lower() for s in ("secure", "httponly", "samesite=lax")
    )
    query = parse_qs(urlparse(response.headers["location"]).query)
    assert query["redirect_uri"] == [ORIGIN + CALLBACK]
    assert query["code_challenge_method"] == ["S256"]
    assert query["scope"] == ["openid"] and query["response_type"] == ["code"]
    changes["nonce"] = query["nonce"][0]
    return {"code": "one-use", "state": query["state"][0]}, query["code_challenge"][0]


async def test_managed_login_across_gateways_and_logout(gateways, provider):
    a, b = gateways
    changes, exchanges = provider
    assert (await a.get("/v1/auth/config")).json() == {"mode": "cognito"}
    assert (await a.post("/v1/session", json={})).status_code == 405
    assert (await a.get("/v1/auth/start", headers={"host": "other.invalid"})).status_code == 400
    query, challenge = await start(a, changes)
    cookie = a.cookies[LOGIN]
    assert (await b.get(CALLBACK, params=query)).headers["location"] == "/?signin=failed"
    assert not exchanges
    reply = await b.get(CALLBACK, params=query, headers={"cookie": f"{LOGIN}={cookie}"})
    assert reply.headers["location"] == "/?signin=success"
    assert reply.headers["referrer-policy"] == "no-referrer"
    assert "must-stay-private" not in str(reply.headers)
    verifier = exchanges[0]["code_verifier"]
    assert (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        == challenge
    )
    assert (await a.get(CALLBACK, params=query)).headers["location"] == "/?signin=failed"
    assert len(exchanges) == 1
    credential = {"cookie": f"{STUDIO}={b.cookies[STUDIO]}"}
    session = (await a.get("/v1/session", headers=credential)).json()
    assert session["user"]["display_name"] == "Learner"
    assert session["config"]["generation_enabled"] is False
    assert "identity1" not in str(session)
    assert (
        await b.delete("/v1/session", headers={"X-Chalk-Request": "studio-v1", "Origin": ORIGIN})
    ).status_code == 204
    assert (await a.get("/v1/session", headers=credential)).status_code == 401
    redirect = (await b.get("/v1/auth/logout")).headers["location"]
    assert redirect.startswith(DOMAIN + "/logout?")
    assert parse_qs(urlparse(redirect).query) == {
        "logout_uri": [ORIGIN + "/"],
        "client_id": ["appclient"],
    }


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"token_use": "access"}, "failed"),
        ({"nonce": "incorrect"}, "failed"),
        ({"aud": "different"}, "failed"),
        ({"iss": ISSUER + "other"}, "failed"),
        ({"exp": 2}, "failed"),
        ({"sub": ""}, "failed"),
        ({"cognito:groups": "chalk-studio"}, "denied"),
        ({"cognito:groups": ["guest"]}, "denied"),
    ],
)
async def test_wrong_claims(gateways, provider, change, reason):
    client = gateways[0]
    changes, _ = provider
    query, _ = await start(client, changes)
    changes.update(change)
    response = await client.get(CALLBACK, params=query)
    assert response.headers["location"] == "/?signin=" + reason
    assert LOGIN not in client.cookies and STUDIO not in client.cookies


async def test_unknown_state_and_duplicate_parameters(gateways, provider):
    client = gateways[0]
    changes, exchanges = provider
    for extra in ({"state": "mismatch"}, {"error": "cancelled"}, {"code": ["first", "second"]}):
        query, _ = await start(client, changes)
        response = await client.get(CALLBACK, params={**query, **extra})
        assert response.headers["location"] == "/?signin=failed"
        assert LOGIN not in client.cookies and STUDIO not in client.cookies
    assert not exchanges


@pytest.mark.parametrize(
    "settings",
    [
        {"CHALK_AUTH_MODE": "local"},
        {"CHALK_AUTH_MODE": "unknown"},
        {"CHALK_COGNITO_GROUP": ""},
        {"CHALK_COGNITO_PREFIX": "other.org/"},
        {"CHALK_PUBLIC_ORIGIN": "http://studio.example.org"},
        {"CHALK_PUBLIC_ORIGIN": ORIGIN + "/"},
    ],
)
async def test_incomplete_hosted_configuration_fails_closed(settings):
    with pytest.raises(ValueError):
        Cognito.configured({**HOSTED, **settings})
