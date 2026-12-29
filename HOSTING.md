# Hosting the private Studio

For a demo without servers, use the [read-only showcase](showcase/). The private application below includes sign-in, streaming and a personal library. Hosting it requires separately configured infrastructure. The local setup in [STUDIO.md](STUDIO.md) works without AWS.

## Topology

Serve the built React files and FastAPI under **one HTTPS origin**. Keep the worker private. Do not configure a browser with a service token, a storage URL or a provider key.

```mermaid
flowchart LR
    Browser -->|HTTPS| Gateway[FastAPI replicas and Studio]
    Browser -->|Managed sign-in| Cognito[Amazon Cognito]
    Gateway -->|Code exchange and ID check| Cognito
    Gateway -->|Gateway role| Control[Convex jobs, sessions and files]
    Worker[Python worker] -->|Worker role| Control
    Worker -->|Default video author| Cerebras
    Worker -->|Speech, alignment, optional video author| Sarvam
    Worker -->|Illustrate| Pruna
    Gateway -->|Loopback| Tutor[Optional private tutor worker]
    Tutor -->|Answers, quizzes, Teach back| Cerebras
    Tutor -->|Voice, note ranking, practice translation| Sarvam
```

Use a dedicated Convex deployment with the functions in `convex/`. Deploy the schema, functions, HTTP actions and cron jobs together before starting the new gateway. A local `scripts/local.py` configuration only targets the anonymous development backend. Never run it against a hosted project.

| Scope | Environment |
| --- | --- |
| Convex only | Two distinct, random secrets of at least 32 characters, `CHALK_GATEWAY_SECRET` and `CHALK_WORKER_SECRET`. Leave `CHALK_DEDICATED_STORAGE` unset until the [retention review](RETENTION.md#unattached-files-in-convex). |
| Gateway and video worker | `CHALK_CONVEX_URL` for the deployment, `CHALK_CONVEX_SITE` for HTTP actions, and `CHALK_ENABLE_PAID=0` initially. |
| Gateway only | The gateway secret, its own independent random `CHALK_API_TOKEN` for CLI access, and the managed sign-in settings below. |
| Video worker | The worker secret and, for approved generation, `SARVAM_API_KEY` and `PRUNA_API_KEY`. The default Inkling 2 Small and other Cerebras models also require `CEREBRAS_API_KEY`. Give the worker persistent private storage for `runs/`. |
| Gateway and optional tutor worker | Keep `CHALK_ENABLE_LIVE=0` until tutoring spend is approved. To enable it, set `CHALK_ENABLE_LIVE=1` and share a distinct random `CHALK_LIVE_SECRET` of at least 32 characters. |
| Tutor worker | Both `CEREBRAS_API_KEY` for Inkling 2 Small and `SARVAM_API_KEY` for speech and other study tools, regardless of the video model. |

[Live tutoring](STUDIO.md#ask-chalk-on-the-live-board) can incur charges even with `CHALK_ENABLE_PAID=0`. Run `uv run --frozen python -m chalk.live_worker` in each gateway network namespace and keep port 8794 on loopback. Forward same-origin WebSocket upgrades for `/v1/jobs/{id}/listen` to the gateway and allow tutor replies to stream without proxy buffering.

## Invite-only sign-in

Use a Cognito user pool with a standard regional issuer, a managed login domain with an AWS prefix and a public app client without a secret. Enable [authorization code with PKCE](https://docs.aws.amazon.com/cognito/latest/developerguide/authorization-endpoint.html) and the `openid` scope. Disable self-registration, create an access group and invite the intended members. A valid sign-in alone does not grant access. The signed ID token must contain the configured group in `cognito:groups`.

For the example origin below, register `https://studio.example.org/v1/auth/callback` as the exact callback URL and `https://studio.example.org/` as the [allowed sign-out URL](https://docs.aws.amazon.com/cognito/latest/developerguide/logout-endpoint.html). Replace the example values as a set. The public origin has **no trailing slash**.

```dotenv
CHALK_AUTH_MODE=cognito
CHALK_PUBLIC_ORIGIN=https://studio.example.org
CHALK_COGNITO_POOL_ID=us-east-1_ExamplePool
CHALK_COGNITO_PREFIX=example-studio
CHALK_COGNITO_CLIENT_ID=exampleclient
CHALK_COGNITO_GROUP=chalk-studio
```

The gateway derives the domain and JWKS location from the prefix and pool. Custom domains and alternative issuers are outside this configuration. A partial configuration fails startup. Hosted mode removes local password login. Keep signed CLI access private because bearer tokens work independently of managed login.

1. Studio loads the sign-in mode from `/v1/auth/config`. Starting sign-in creates a five-minute Secure, HttpOnly, SameSite=Lax cookie with a random verifier, state and nonce. Convex stores only its digest.
2. The gateway checks the returned state, consumes the transaction once, exchanges the code at the [token endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/token-endpoint.html) and [checks the ID token](https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-using-tokens-verifying-a-jwt.html). It verifies the RS256 signature with the pool keys, issuer, audience, validity times, token use, nonce and group membership. A failed exchange requires starting sign-in again.
3. The owner is derived from the pool issuer and stable subject. A matching display name, email or local account does not link a library. Provider tokens are discarded. Studio receives a private 12-hour cookie. Convex checks its digest on each request, across all gateway replicas.
4. Sign-out first revokes the browser's Studio and viewing credentials in Convex. Then the browser navigates to Cognito sign-out. Other devices have independent sessions. Changes to group membership take effect at the next sign-in. Existing sessions can last until expiry, so disable paid generation and live tutoring and revoke active sessions if access must stop immediately.

## Release checks

When the gateway and workers share a host, set `CHALK_WAKE_FILE` to the same absolute path in each service. Create an empty file before startup with gateway write access and worker stat access. The gateway updates its timestamp when it queues work. Idle workers check the timestamp locally and back off remote claims, then poll Convex periodically even if a hint is missed. Convex remains authoritative. Leave this variable unset on separate hosts.

Use Python 3.12, uv and Node 24. Run `uv sync --locked`, `npm ci` and `npm run check` from the repository root. Serve only the built Studio and explicit player assets through the gateway. The CLI viewer also needs the installed HLS.js distribution. Keep `.env*`, run directories, screenshots, private receipts and local Convex state out of the deployment bundle.

For example, on a host with a trusted HTTPS reverse proxy at loopback, preserve the public host and overwrite `X-Forwarded-Proto` with `https`. Reject external traffic to the upstream port. Run the services in separate environments.

```sh
uv run --frozen uvicorn chalk.gateway:create_app --factory --host 127.0.0.1 --port 8793 --workers 2 --proxy-headers --forwarded-allow-ips 127.0.0.1 --no-access-log
uv run --frozen python -m chalk.worker
```

Use the appropriate trusted proxy address for your own network. Avoid logging query strings, one-time paths, request bodies, cookies and authorization headers at the proxy. Pass through `Range` and `Set-Cookie` and honor private, no-store responses. Gate public login traffic at the edge. Restrict gateway health checks to the configured origin. No sticky sessions are required.

Before enabling provider spending, verify invite rejection, sign-in, replica replacement, saved playback, range download, sign-out and denial of the old cookie on a second replica. Enable generation only with an approved account budget. Every admitted member and each valid CLI token can submit paid jobs if both services enable it. There is no per-user spending cap.

For rollback, disable paid submissions, let active jobs settle and preserve the private worker data. Keep the additive session and file tables. A gateway version using process-local sessions requires fresh sign-in. Never expose a local-password gateway to the public as a fallback.
