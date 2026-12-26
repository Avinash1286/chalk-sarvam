"""Initialize only the isolated anonymous Convex deployment in this checkout."""

import os
import secrets
import subprocess
from pathlib import Path

from dotenv import dotenv_values

local = dotenv_values(".env.local", interpolate=False)
url = "http://127.0.0.1:3290"
site = "http://127.0.0.1:3291"
if not (
    (local.get("CONVEX_DEPLOYMENT") or "").startswith("anonymous:")
    and local.get("CONVEX_URL") == url
    and local.get("CONVEX_SITE_URL") == site
) or any(
    os.getenv(k)
    for k in (
        "CONVEX_DEPLOYMENT",
        "CONVEX_DEPLOY_KEY",
        "CONVEX_SELF_HOSTED_URL",
        "CONVEX_SELF_HOSTED_ADMIN_KEY",
    )
):
    raise SystemExit(
        "Start the anonymous backend on 3290/3291 first. Clear other deployment overrides."
    )

path = Path(".env.stage4")
roles = ("CHALK_GATEWAY_SECRET", "CHALK_WORKER_SECRET")
if not path.exists():
    with path.open("x", encoding="utf-8") as out:
        os.chmod(path, 0o600)
        print(f"CHALK_CONVEX_URL={url}\nCHALK_CONVEX_SITE={site}", file=out)
        for key in (*roles, "CHALK_API_TOKEN"):
            print(f"{key}={secrets.token_urlsafe(40)}", file=out)
        print("CHALK_ENABLE_PAID=0", file=out)

env = dotenv_values(path, interpolate=False)
if env.get("CHALK_CONVEX_URL") != url or env.get("CHALK_CONVEX_SITE") != site:
    raise SystemExit("Expected the local development environment.")
payload = "".join(f"{k}={env[k]}\n" for k in roles)
result = subprocess.run(
    ["node", "node_modules/convex/bin/main.js", "env", "set", "--env-file", ".env.local"],
    input=payload,
    text=True,
    capture_output=True,
    env={**os.environ, "CONVEX_AGENT_MODE": "anonymous", "CONVEX_DISABLE_TELEMETRY": "1"},
)
if result.returncode:
    raise SystemExit(
        "Could not set local role secrets. Check that this backend is up and uses the same .env.stage4 file."
    )
print("Private local access configured. Keep .env.stage4 out of source control.")
