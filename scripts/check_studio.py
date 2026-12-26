"""Run Studio in installed Chrome against a dedicated, idle local Convex queue."""

import argparse
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from chalk.accounts import provision
from chalk.control import settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--saved", action="store_true", help="Require both live topics, with spending disabled."
    )
    mode.add_argument("--live", action="store_true", help="Spend credits for two short lessons.")
    args = parser.parse_args()
    env = settings()
    if (
        env.get("CHALK_CONVEX_SITE") != "http://127.0.0.1:3291"
        or env.get("CHALK_CONVEX_URL") != "http://127.0.0.1:3290"
    ):
        raise SystemExit("Use a dedicated local backend with no other workers.")
    if not Path("studio/dist/index.html").is_file():
        raise SystemExit("Run npm run build first.")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    base = "http://127.0.0.1:" + port
    password = secrets.token_urlsafe(32)
    with TemporaryDirectory() as temp:
        provision(
            Path(temp),
            "Student",
            password,
            cli_token=env["CHALK_API_TOKEN"] if args.live or args.saved else None,
        )
        provision(Path(temp), "Visitor", password)
        # Only this short-lived gateway accepts the two temporary logins.
        local = {
            **os.environ,
            "CHALK_ACCOUNTS": temp,
            "CHALK_ENABLE_PAID": "0" if args.saved else "1",
        }
        local.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
        processes = []
        try:
            processes.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "chalk.gateway:create_app",
                        "--factory",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        port,
                        "--no-access-log",
                        "--no-proxy-headers",
                    ],
                    env=local,
                )
            )
            with httpx.Client(base_url=base, trust_env=False) as client:
                for _ in range(100):
                    if processes[0].poll() is not None:
                        raise SystemExit("Gateway stopped.")
                    try:
                        if client.get("/").status_code == 200:
                            break
                    except httpx.ConnectError:
                        pass
                    time.sleep(0.15)
                else:
                    raise SystemExit("Gateway unavailable.")
            worker = "chalk.worker" if args.live or args.saved else "tests.studio_worker"
            task = subprocess.Popen(
                [sys.executable, "-m", worker], env=local, stdout=subprocess.PIPE, text=True
            )
            processes.append(task)
            if task.stdout.readline().strip() != "Worker ready.":
                raise SystemExit("Worker failed to start.")
            print("Worker ready. Opening Chrome.", flush=True)
            result = subprocess.run(
                ["node", "scripts/studio.mjs"],
                env={
                    **os.environ,
                    "CHECK_PASSWORD": password,
                    "CHECK_ORIGIN": base,
                    "CHECK_MODE": "saved" if args.saved else "live" if args.live else "offline",
                },
            )
            return result.returncode
        finally:
            for child in reversed(processes):
                child.terminate()
                child.wait(timeout=15)


if __name__ == "__main__":
    raise SystemExit(main())
