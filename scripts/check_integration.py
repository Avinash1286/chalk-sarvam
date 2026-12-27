"""Run the isolated Convex checks and preserve diagnostics even on detached Windows shells."""

import os
import subprocess
import sys
from pathlib import Path


def main():
    python = sys.executable
    npm = "npm.cmd" if os.name == "nt" else "npm"
    checks = [
        [python, "scripts/local.py"],
        [python, "-m", "scripts.check_sessions", "--expiry"],
        [python, "-m", "scripts.check_library"],
        [python, "-m", "scripts.check_control"],
        [npm, "run", "test:chrome"],
    ]
    with Path("../integration.log").open("x", encoding="utf-8") as log:
        for args in checks:
            print("+", *args[1:], file=log, flush=True)
            proc = subprocess.run(args, stdout=log, stderr=subprocess.STDOUT)
            if proc.returncode:
                raise SystemExit(proc.returncode)
    with Path(".verified").open("x") as marker:
        marker.write("ok")


if __name__ == "__main__":
    main()
