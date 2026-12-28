"""Measure fresh private lessons in installed Chrome. Dry run unless explicitly armed."""

import argparse
import json
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from decimal import Decimal
from zipfile import ZipFile

import httpx
from dotenv import dotenv_values

from chalk.accounts import provision
from chalk.options import Generation
from scripts.bench_meter import BOARD_COST, connect, initialize
from scripts.bench_results import SUITES, assess, pendulum, read, requests, summarize, totals
from scripts.verify_local import (
    BACKEND,
    NPM,
    ROOT,
    WINDOWS,
    check_ports,
    environment,
    process_tree,
    revisions,
    verification_directory,
)

PY = [sys.executable, "-B"]
PORTS = ["--local-cloud-port", "3290", "--local-site-port", "3291"]


@contextmanager
def process(cmd, src, env, log):
    with (
        log.open("xb") as out,
        subprocess.Popen(
            cmd,
            cwd=src,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=not WINDOWS,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0,
        ) as proc,
    ):
        try:
            with process_tree(proc):
                yield proc
        finally:
            if proc.poll() is None:
                proc.kill()


def wait_until(ready, procs, timeout, what):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if ready():
            return
        if any(p.poll() is not None for p in procs):
            raise SystemExit(f"Process stopped during {what}. Inspect private logs.")
        time.sleep(0.3)
    raise SystemExit(f"Timed out during {what}. Inspect private logs.")


def run(cmd, src, env, log, timeout=180, monitor=()):
    with process(cmd, src, env, log) as proc:
        wait_until(lambda: proc.poll() is not None, monitor, timeout, log.stem)
        if proc.returncode:
            raise SystemExit(f"Failed at {log.stem}. Inspect private logs.")


def output(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")
    temp.replace(path)


def status(directory, save=False):
    ledger = directory / "charges.db"
    if not ledger.is_file():
        raise SystemExit("No campaign ledger found.")
    with connect(ledger) as db:
        charges = db.execute("SELECT * FROM charges ORDER BY id").fetchall()
        caps = {r["currency"]: r["cap"] / 1e6 for r in db.execute("SELECT * FROM budget")}
    print(
        f"Estimated including holds {totals(charges)} / {caps}. {len(charges)} paid submissions.",
        flush=True,
    )
    for name, suite in SUITES.items():
        results = {}
        for key, case in suite.items():
            folder = directory / key
            if not folder.is_dir():
                continue
            if not (folder / "finished").is_file():
                pending = [r["op"] for r in charges if r["trial"] == key and not r["ended"]]
                print(f"{key}: active or interrupted. Outstanding POSTs {pending}.")
                continue
            row = assess(folder, case, requests(ledger, key))
            row["revision"] = read(folder / "source.json").get("revision")
            results[key] = row
            print(
                f"{key}: verified={row['verified']} first play={row['browser'].get('playingMs')} ms"
            )
        if results:
            summary = summarize(results, len(suite))
            print(name, summary, flush=True)
            if save:
                output(directory / (name + ".json"), {"summary": summary, "lessons": results})


def trial(src, env, directory, key, case, commit, services, login, keys):
    folder = directory / key
    folder.mkdir(mode=0o700)
    output(folder / "source.json", {"revision": commit})
    ledger = directory / "charges.db"
    print(f"Starting {key} ({case.language}, {case.seconds}s).", flush=True)
    note = ""
    if case.pdf:
        pdf = folder / "pendulum.pdf"
        pdf.write_bytes(pendulum())
        note = str(pdf)
    worker = {**env, **keys, "BENCH_LEDGER": str(ledger), "BENCH_TRIAL": key}
    chrome = {
        **env,
        **login,
        "CHECK_MODE": "fresh",
        "CHECK_TOPICS": json.dumps([case.topic]),
        "CHECK_SECONDS": str(case.seconds),
        "CHECK_LANGUAGE": case.language,
        "CHECK_NOTES": note,
        "BENCH_OUTPUT": str(folder),
    }
    log = folder / "worker.log"
    try:
        with process([*PY, "-m", "scripts.bench_meter", "--once"], src, worker, log) as job:
            wait_until(
                lambda: b"Worker ready." in log.read_bytes(), [*services, job], 90, "worker startup"
            )
            run(["node", "scripts/studio.mjs"], src, chrome, folder / "chrome.log", 750, services)
            if job.wait(timeout=15):
                raise SystemExit("Worker did not publish a complete movie.")
    finally:
        # The only job in this isolated worker is the one claimed above.
        produced = list((src / "runs").glob("generated-*"))
        if len(produced) == 1:
            produced[0].rename(folder / "run")
        (folder / "finished").touch()
        status(directory, save=True)
    if not assess(folder, case, requests(ledger, key))["verified"]:
        raise SystemExit("Evidence incomplete. Stopping before the next case.")


def serve(directory, cases, keys):
    check_ports()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    base = "http://127.0.0.1:" + port
    commit = next(iter(revisions(False)))
    print(f"Exporting {commit}.", flush=True)
    logs = directory / ("startup-" + secrets.token_hex(5))
    logs.mkdir()
    with verification_directory(directory) as tmp:
        src = tmp / "src"
        env = environment(tmp / "home")
        env.update(
            OMP_NUM_THREADS="1",
            OPENBLAS_NUM_THREADS="1",
            MKL_NUM_THREADS="1",
            PYTHONDONTWRITEBYTECODE="1",
        )
        zipfile = tmp / "source.zip"
        subprocess.run(
            ["git", "--no-replace-objects", "archive", "--format=zip", "-o", zipfile, commit],
            cwd=ROOT,
            check=True,
        )
        with ZipFile(zipfile) as archive:
            archive.extractall(src)
        if any(
            (src / p).exists() for p in (".env", ".env.local", ".env.stage4", ".convex", "runs")
        ):
            raise SystemExit("Refusing to use tracked local state.")
        run([NPM, "ci", "--prefer-offline", "--no-audit", "--no-fund"], src, env, logs / "npm.log")
        run([NPM, "run", "build"], src, env, logs / "build.log")
        check_ports()
        log = logs / "convex.log"
        cmd = [
            "node",
            "--require",
            "./scripts/convex-loopback.cjs",
            "node_modules/convex/bin/main.js",
            "dev",
            "--tail-logs",
            "disable",
            *PORTS,
            "--local-backend-version",
            BACKEND,
        ]
        with process(cmd, src, env, log) as convex:
            wait_until(
                lambda: (
                    (src / ".env.local").is_file() and b"Convex functions ready" in log.read_bytes()
                ),
                [convex],
                120,
                "local Convex startup",
            )
            run([*PY, "scripts/local.py"], src, env, logs / "access.log", monitor=[convex])
            password = secrets.token_urlsafe(32)
            provision(tmp / "accounts", "Student", password)
            login = {"CHECK_ORIGIN": base, "CHECK_PASSWORD": password}
            local = {**env, "CHALK_ENABLE_PAID": "1", "CHALK_ACCOUNTS": str(tmp / "accounts")}
            gateway = [
                *PY,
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
            ]
            with process(gateway, src, local, logs / "gateway.log") as api:
                with httpx.Client(base_url=base, trust_env=False, timeout=2) as client:

                    def ready():
                        try:
                            return client.get("/").status_code == 200
                        except httpx.HTTPError:
                            return False

                    wait_until(ready, [api, convex], 40, "gateway startup")
                for key, case in cases.items():
                    trial(src, local, directory, key, case, commit, [api, convex], login, keys)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=(*SUITES, "status", "report"))
    parser.add_argument("--campaign", default="release")
    parser.add_argument("--only", nargs="+", help="Subset of named cases, in the order supplied")
    parser.add_argument("--live", action="store_true", help="Spend provider credits")
    parser.add_argument("--usd", type=Decimal, help="Entire campaign Pruna cap")
    parser.add_argument("--inr", type=Decimal, help="Entire campaign Sarvam cap")
    args = parser.parse_args()
    if not re.fullmatch("[a-z0-9][a-z0-9_-]{0,30}", args.campaign):
        parser.error("Use a simple campaign label.")
    directory = ROOT / ".local" / "benchmarks" / args.campaign
    if args.suite not in SUITES:
        return status(directory, save=args.suite == "report")
    suite = SUITES[args.suite]
    if args.only and (set(args.only) - suite.keys() or len(set(args.only)) != len(args.only)):
        parser.error(f"Choose distinct cases from {list(suite)}.")
    cases = {k: suite[k] for k in args.only or suite}
    for name, case in cases.items():
        print(name, case.language, case.seconds, "s", case.boards, "boards")
    print(
        f"Planned boards at list price: USD {sum(c.boards for c in cases.values()) * BOARD_COST / 1e6:.3f}"
    )
    if not args.live:
        print("Dry run. No providers, credentials, services or browser.")
        return
    if any(v is None or not v.is_finite() or not 0 < v <= 10000 for v in [args.usd, args.inr]):
        parser.error("Live runs require positive --usd and --inr campaign caps.")
    for key, case in cases.items():
        if (directory / key).exists():
            parser.error(f"{key} already attempted. Choose unclaimed cases explicitly with --only.")
        Generation(language=case.language, topic=case.topic, seconds=case.seconds)
    if shutil.disk_usage(ROOT).free < 3 * 1024**3:
        raise SystemExit("Reserve 3 GiB of local space before running.")
    source = dotenv_values(ROOT / ".env", encoding="utf-8-sig", interpolate=False)
    keys = {key: source.get(key) for key in ("SARVAM_API_KEY", "PRUNA_API_KEY")}
    if not all(keys.values()):
        raise SystemExit("Worker credentials unavailable.")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    initialize(directory / "charges.db", int(args.usd * 1_000_000), int(args.inr * 1_000_000))
    serve(directory, cases, keys)


if __name__ == "__main__":
    main()
