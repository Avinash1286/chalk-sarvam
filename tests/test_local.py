"""The local initializer must stay on the disposable backend, including in Vite projects."""

import runpy
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/local.py"
ANONYMOUS = "CONVEX_DEPLOYMENT=anonymous:test\n"
URLS = "CONVEX_URL=http://127.0.0.1:3290\nCONVEX_SITE_URL=http://127.0.0.1:3291\n"
VITE = URLS.replace("CONVEX_", "VITE_CONVEX_")


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in (
        "CHALK_VERIFY_BACKEND",
        "CONVEX_DEPLOYMENT",
        "CONVEX_DEPLOY_KEY",
        "CONVEX_SELF_HOSTED_URL",
        "CONVEX_SELF_HOSTED_ADMIN_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    run = Mock(return_value=subprocess.CompletedProcess([], 0))
    monkeypatch.setattr(subprocess, "run", run)
    return run


def test_export_only_accepts_its_own_loopback_pair(cli, monkeypatch):
    monkeypatch.setenv("CHALK_VERIFY_BACKEND", "1")
    Path(".env.local").write_text(ANONYMOUS + VITE)
    with pytest.raises(SystemExit, match="anonymous backend"):
        runpy.run_path(str(SCRIPT))
    cli.assert_not_called()
    Path(".env.local").write_text(ANONYMOUS + VITE.replace("329", "339"))
    runpy.run_path(str(SCRIPT))
    cli.assert_called_once()
    assert "CHALK_CONVEX_URL=http://127.0.0.1:3390" in Path(".env.stage4").read_text()
    assert "CHALK_CONVEX_SITE=http://127.0.0.1:3391" in Path(".env.stage4").read_text()


@pytest.mark.parametrize("urls", [VITE, URLS, URLS + VITE])
def test_anonymous_initialization(cli, urls):
    Path(".env.local").write_text(ANONYMOUS + urls)
    runpy.run_path(str(SCRIPT))
    cli.assert_called_once()
    assert cli.call_args.kwargs["env"]["CONVEX_AGENT_MODE"] == "anonymous"
    assert "CHALK_API_TOKEN" not in cli.call_args.kwargs["input"]
    assert "CHALK_ENABLE_PAID=0" in Path(".env.stage4").read_text()


@pytest.mark.parametrize(
    "config",
    [
        "CONVEX_DEPLOYMENT=dev:test\n" + VITE,
        ANONYMOUS + URLS + VITE.replace("3290", "9999"),
        ANONYMOUS + VITE.replace("3291", "9999"),
        ANONYMOUS + VITE + "CONVEX_DEPLOY_KEY=unexpected\n",
        ANONYMOUS + VITE.splitlines()[0],
    ],
)
def test_refuse_ambiguous_or_nonlocal_configuration(cli, config):
    Path(".env.local").write_text(config)
    with pytest.raises(SystemExit, match="anonymous backend"):
        runpy.run_path(str(SCRIPT))
    cli.assert_not_called()
    assert not Path(".env.stage4").exists()
