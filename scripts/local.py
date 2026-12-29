"""Initialize only the isolated anonymous Convex deployment in this checkout."""

import os
import secrets
import subprocess
from pathlib import Path

from dotenv import dotenv_values

if __package__ is None:  # python scripts/local.py
    from local_ports import local_urls
else:
    from scripts.local_ports import local_urls

local = dotenv_values(".env.local", interpolate=False)
url, site = local_urls()
# The CLI prefixes both public URLs in a Vite checkout. Every declared pair must agree.
urls = {
    (local.get(prefix + "CONVEX_URL"), local.get(prefix + "CONVEX_SITE_URL"))
    for prefix in ("", "VITE_")
    if prefix + "CONVEX_URL" in local or prefix + "CONVEX_SITE_URL" in local
}
overrides = ("CONVEX_DEPLOY_KEY", "CONVEX_SELF_HOSTED_URL", "CONVEX_SELF_HOSTED_ADMIN_KEY")
if not (
    (local.get("CONVEX_DEPLOYMENT") or "").startswith("anonymous:")
    and urls == {(url, site)}
    and not os.getenv("CONVEX_DEPLOYMENT")
    and not any(os.getenv(k) or local.get(k) for k in overrides)
):
    raise SystemExit(
        f"Start the anonymous backend at {url} and {site}. Clear other deployment overrides."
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
