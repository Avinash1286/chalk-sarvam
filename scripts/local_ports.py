"""Pin local development and clean-export verification to separate loopback deployments."""

import os

DEVELOPMENT = (3290, 3291)
VERIFICATION = (3390, 3391)


def local_urls():
    ports = VERIFICATION if os.environ.get("CHALK_VERIFY_BACKEND") == "1" else DEVELOPMENT
    return tuple(f"http://127.0.0.1:{port}" for port in ports)


def require_isolated_backend(env):
    if (env.get("CHALK_CONVEX_URL"), env.get("CHALK_CONVEX_SITE")) != local_urls():
        raise SystemExit("Expected an isolated local backend on the configured loopback ports.")
