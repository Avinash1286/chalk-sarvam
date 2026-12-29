"""Verify committed snapshots in isolated directories before Git sends any refs."""

import argparse
import ctypes
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from zipfile import ZipFile

if __package__ is None:  # python scripts/verify_local.py
    from local_ports import DEVELOPMENT, VERIFICATION
else:
    from scripts.local_ports import DEVELOPMENT, VERIFICATION

ROOT = Path(__file__).resolve().parents[1]
CLIP = Path("outputs/checkpoint/Chalk-AI-Sarvam-Demo.mp4")
BACKEND = "precompiled-2026-12-21-26984c6"
WINDOWS = os.name == "nt"
NPM = "npm.cmd" if WINDOWS else "npm"
UV = ("uv", "run", "--frozen")


def revisions(pre_push):
    refs = ["HEAD"]
    if pre_push:
        refs = []
        for line in sys.stdin.buffer:
            _, oid, _, _ = line.split()
            if oid.strip(b"0"):  # A deleted ref has no new tip.
                refs.append(oid.decode("ascii"))
    return dict.fromkeys(
        subprocess.check_output(
            ["git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"],
            cwd=ROOT,
            text=True,
        ).strip()
        for ref in refs
    )


def environment(home):
    # Allow system paths and package caches. Discard Git, provider, account and deployment overrides.
    keep = (
        "PATH PATHEXT SYSTEMROOT WINDIR SYSTEMDRIVE COMSPEC TEMP TMP TMPDIR LANG LC_ALL "
        "LOCALAPPDATA PROGRAMFILES PROGRAMFILES(X86) PROGRAMDATA PROCESSOR_ARCHITECTURE "
        "NUMBER_OF_PROCESSORS DISPLAY XAUTHORITY"
    ).split()
    env = {key: os.environ[key] for key in keep if key in os.environ}
    home.mkdir()
    cache = Path(os.environ["LOCALAPPDATA"]) if WINDOWS else Path.home() / ".cache"
    scratch = home / ("AppData/Local" if WINDOWS else ".cache")
    if WINDOWS:
        # Chrome needs a coherent Windows profile to resolve its default data path.
        # Playwright launches against its own temporary, non-default profile.
        scratch.mkdir(parents=True)
        env["LOCALAPPDATA"] = str(scratch)
    binary = (
        Path("convex/binaries")
        / BACKEND
        / ("convex-local-backend.exe" if WINDOWS else "convex-local-backend")
    )
    if (cache / binary).is_file():
        target = scratch / binary
        target.parent.mkdir(parents=True)
        shutil.copy(cache / binary, target)
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        APPDATA=str(home),
        UV_CACHE_DIR=str(cache / ("uv/cache" if WINDOWS else "uv")),
        UV_PYTHON=sys._base_executable,
        UV_LINK_MODE="copy",
        npm_config_cache=str(cache / "npm-cache" if WINDOWS else Path.home() / ".npm"),
        PYTHONUTF8="1",
        CONVEX_AGENT_MODE="anonymous",
        CONVEX_DISABLE_TELEMETRY="1",
        CHALK_ENABLE_PAID="0",
    )
    return env


def check_ports(ports=DEVELOPMENT):
    for port in ports:
        with socket.socket() as sock:
            if WINDOWS:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                sock.bind(("127.0.0.1", port))
            except OSError as exc:
                raise SystemExit(
                    f"Cannot reserve localhost:{port}. Port is already in use."
                ) from exc


@contextmanager
def process_tree(proc):
    # npm, Chrome and Convex spawn grandchildren. Only clean up this command's descendants.
    if WINDOWS:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = ctypes.c_void_p
        job = ctypes.c_void_p(kernel.CreateJobObjectW(None, None))
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not kernel.AssignProcessToJobObject(job, ctypes.c_void_p(proc._handle)):
                if proc.poll() is None:
                    raise ctypes.WinError(ctypes.get_last_error())
            yield
        finally:
            kernel.TerminateJobObject(job, 1)
            kernel.CloseHandle(job)
    else:
        try:
            yield
        finally:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGINT)
                with suppress(subprocess.TimeoutExpired):
                    proc.wait(timeout=5)
                os.killpg(proc.pid, signal.SIGKILL)


def copy_gallery_media(src):
    """Copy only the outgoing gallery's selected movies into the clean checkout."""
    lessons = json.loads((src / "showcase/lessons.json").read_bytes())
    if not isinstance(lessons, list) or not lessons:
        raise SystemExit("The public gallery must list at least one lesson.")
    files = []
    for lesson in lessons:
        name = lesson["source"]
        if not re.fullmatch(r"(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.mp4", name):
            raise SystemExit("Invalid public movie path.")
        path = Path("outputs") / name
        for base in (ROOT, src):
            if (base / path).resolve() != base / path:
                raise SystemExit("Public movie paths cannot use links.")
        files.append(path)
    if not any((ROOT / path).exists() for path in files):
        return False
    # Missing members of a partial set fail here. The gallery builder checks each digest.
    for path in files:
        (src / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, src / path)
    return True


def verify(src, env):
    def run(*command):
        print("+", *command, flush=True)
        with subprocess.Popen(
            command,
            cwd=src,
            env=env,
            stdin=subprocess.DEVNULL,
            start_new_session=not WINDOWS,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0,
        ) as proc:
            try:
                with process_tree(proc):
                    code = proc.wait(timeout=600)
                    if code:
                        raise subprocess.CalledProcessError(code, command)
            finally:
                if proc.poll() is None:
                    proc.kill()

    check_ports(VERIFICATION)
    env["CHALK_VERIFY_BACKEND"] = "1"
    run("node", "-e", "if (process.versions.node.split('.')[0] !== '24') process.exit(1)")
    python_install = ("uv", "sync", "--locked")
    node_install = (NPM, "ci", "--prefer-offline", "--no-audit", "--no-fund")
    if os.environ.get("CHALK_VERIFY_SERIAL") == "1":
        run(*python_install)
        run(*node_install)
        # Useful on laptops with little memory to spare for multiple Chrome
        # profiles, media encoders and local ONNX sessions at the same time.
        env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
        check_python(run)
        check_gallery(src, run)
        check_studio(src, run)
        return
    # Keep Chrome and video rendering out of the same peak memory window.
    # Run two lanes, with the Python unit suite alongside the public gallery.
    # Studio gets the machine to itself for the Convex and browser checks.
    env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    with ThreadPoolExecutor(max_workers=1) as pool:
        # .venv and node_modules are independent within each clean export.
        # Require both installers to finish successfully before any checks run.
        install = pool.submit(run, *python_install)
        run(*node_install)
        install.result()
        units = pool.submit(check_python, run)
        check_gallery(src, run)
        units.result()
    check_studio(src, run)


def check_studio(src, run):
    run(NPM, "run", "check")
    run("node", "studio/tests/auth.mjs")
    check_backend(src, run)


def check_python(run):
    targets = ("chalk", "tests", "scripts", "showcase")
    run(*UV, "ruff", "check", *targets)
    run(*UV, "ruff", "format", "--check", *targets)
    run(*UV, "python", "-m", "pytest", "-q")
    run(
        *UV,
        "python",
        "-m",
        "chalk",
        "preview",
        "--seconds",
        "60",
        "--topic",
        "How does a rainbow form?",
    )


def check_gallery(src, run):
    if (ROOT / CLIP).is_file():
        (src / CLIP).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / CLIP, src / CLIP)
        run(*UV, "python", "showcase/build.py")
        run("node", "showcase/check.mjs")
    else:
        print("No approved clip found. Skipping the 15-second demo playback check.", flush=True)

    run("node", "--check", "showcase/gallery-check.mjs")
    if copy_gallery_media(src):
        run(NPM, "run", "build:gallery")
        run("node", "showcase/gallery-check.mjs")
    else:
        run(NPM, "run", "build:gallery-ui")
        print("No gallery movies found. Skipping gallery packaging and playback.", flush=True)


def check_backend(src, run):
    check_ports(VERIFICATION)
    # --once waits for --start after a successful deployment and shuts down the backend on exit.
    # Require a completion marker as well so an interrupted child cannot report success.
    # On Windows the CLI detaches the shell. Keep its output even if a check fails.
    log = src.parent / "integration.log"
    try:
        run(
            "node",
            "--require",
            "./scripts/convex-loopback.cjs",
            "node_modules/convex/bin/main.js",
            "dev",
            "--once",
            "--tail-logs",
            "disable",
            "--local-cloud-port",
            str(VERIFICATION[0]),
            "--local-site-port",
            str(VERIFICATION[1]),
            "--local-backend-version",
            BACKEND,
            "--start",
            "uv run --frozen python scripts/check_integration.py",
        )
    finally:
        if log.exists():
            print(log.read_text(encoding="utf-8", errors="replace"), flush=True)
    if not (src / ".verified").is_file():
        raise SystemExit("Local integration checks did not finish.")
    report = json.loads((src / "outputs/studio-offline/report.json").read_bytes())
    if not report["passed"] or len(report["lessons"]) != 2:
        raise SystemExit("Offline Studio playback checks did not finish.")
    for lesson in report["lessons"]:
        print(
            f"Chrome {lesson['language']} played to the end. "
            f"Playback {lesson['playingMs']} ms, {len(lesson['waitsMs'])} post-start waits, "
            f"{lesson['resets']} resets, {lesson['dropped']} dropped frames.",
            flush=True,
        )


@contextmanager
def verification_directory(local):
    # npm can create nested dependency paths past MAX_PATH. Let tempfile handle
    # those during cleanup, but keep ordinary paths for Git, npm and Chrome.
    root = Path(local if local is not None else gettempdir()).resolve()
    parent = str(root)
    if WINDOWS and not parent.startswith("\\\\"):
        parent = "\\\\?\\" + parent
    directory = TemporaryDirectory(prefix="verify-", dir=parent)
    try:
        yield root / Path(directory.name).name
    finally:
        # Windows can briefly retain the executable handle after TerminateJobObject.
        # Retry only cleanup of our own export. Never suppress a failed check.
        deadline = time.monotonic() + 15
        while True:
            try:
                directory.cleanup()
                break
            except PermissionError:
                if not WINDOWS or time.monotonic() >= deadline:
                    raise
                time.sleep(0.25)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pre-push", action="store_true", help="Read Git's pre-push ref updates.")
    for commit in revisions(parser.parse_args().pre_push):
        start = time.monotonic()
        print(f"Verifying {commit} in a clean export.", flush=True)
        local = ROOT / ".local"
        local.mkdir(exist_ok=True)
        if shutil.disk_usage(local).free < 3 * 1024**3:
            # Keep a private random directory, while leaving room for runtime jobs.
            local = None
        with verification_directory(local) as tmp:
            src = tmp / "src"
            archive = tmp / "source.zip"
            subprocess.run(
                ["git", "--no-replace-objects", "archive", "--format=zip", "-o", archive, commit],
                cwd=ROOT,
                check=True,
            )
            with ZipFile(archive) as contents:
                contents.extractall(src)
            private = (".env", ".env.local", ".env.stage4", ".convex", ".verified")
            if any((src / name).exists() for name in private):
                raise SystemExit(
                    "Private deployment state or a test marker is tracked. Push blocked."
                )
            verify(src, environment(tmp / "home"))
        print(f"Passed {commit[:12]} in {time.monotonic() - start:.1f}s.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"Local verification failed. {exc}") from exc
