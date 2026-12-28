"""Offline coverage. No network, services or Chrome needed."""

import gzip
import hashlib
import sys
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import httpx
import pytest
from pypdf import PdfReader

from scripts import bench_suite
from scripts.bench_meter import (
    BOARD_COST,
    CHAT_HOLD,
    PRUNA,
    SARVAM,
    STT,
    TTS,
    initialize,
    metered,
    quote,
    reserve,
    usage,
)
from scripts.bench_results import (
    LANGUAGES,
    STREAMING,
    assess,
    pendulum,
    requests,
    summarize,
)


def test_case_matrix_and_dry_run(monkeypatch):
    assert len(STREAMING) == 6 and len(LANGUAGES) == 5
    assert sum(c.boards for c in STREAMING.values()) == 17
    assert len({c.language for c in LANGUAGES.values()}) == 5
    pages = PdfReader(BytesIO(pendulum())).pages
    assert len(pages) == 3 and "mass" in pages[2].extract_text()
    monkeypatch.setattr(
        bench_suite, "dotenv_values", lambda *a, **k: pytest.fail("Credentials accessed")
    )
    monkeypatch.setattr(bench_suite, "serve", lambda *a: pytest.fail("Started a service"))
    for suite in ("languages", "streaming"):
        monkeypatch.setattr(sys, "argv", ["runner", suite])
        bench_suite.main()
    for flags in (
        ["--live"],
        ["--live", "--usd", "NaN", "--inr", "1"],
        ["--only", "neurons", "neurons"],
        ["--campaign", "../outside"],
    ):
        monkeypatch.setattr(sys, "argv", ["runner", "streaming", *flags])
        with pytest.raises(SystemExit):
            bench_suite.main()


def test_parallel_charges_share_cap(tmp_path):
    ledger = tmp_path / "charges.db"
    initialize(ledger, 2 * BOARD_COST, CHAT_HOLD)
    with pytest.raises(ValueError, match="Budget changed"):
        initialize(ledger, 3 * BOARD_COST, CHAT_HOLD)

    def board(_):
        try:
            reserve(ledger, "test", "USD", "board", BOARD_COST)
            return 1
        except RuntimeError:
            return 0

    with ThreadPoolExecutor(max_workers=5) as pool:
        assert sum(pool.map(board, range(15))) == 2
    with pytest.raises(RuntimeError):
        reserve(ledger, "other", "USD", "board", BOARD_COST)
    reserve(ledger, "other", "INR", "chat", CHAT_HOLD)
    assert len(requests(ledger, "test")) == 2


def test_prices_cover_the_live_adapter_inputs():
    image = {
        "mode": "quality",
        "aspect_ratio": "custom",
        "width": 1536,
        "height": 864,
        "prompt_upsampling": True,
        "output_format": "png",
    }

    def board():
        return httpx.Request("POST", PRUNA, headers={"model": "p-image-2"}, json={"input": image})

    assert quote(board()) == ("USD", "board", 14000)
    image["mode"] = "max"
    with pytest.raises(ValueError):
        quote(board())
    assert (
        quote(httpx.Request("POST", TTS, json={"model": "bulbul:v4-flash", "text": "अब"}))[2]
        == 4000
    )
    assert (
        quote(
            httpx.Request("POST", STT, files={"file": ("speech.wav", bytes(48000), "audio/wav")})
        )[2]
        == 16334
    )
    with pytest.raises(ValueError):
        quote(httpx.Request("POST", SARVAM, json={"model": "unknown"}))


def test_streaming_and_unknown_transports(tmp_path):
    ledger = tmp_path / "charges.db"
    initialize(ledger, 1, 2 * CHAT_HOLD)
    prompt = httpx.Request("POST", SARVAM, json={"model": "sarvam-105b"})
    payload = b'{"usage":{"prompt_tokens":20,"completion_tokens":45}}'
    assert usage(gzip.compress(payload), "gzip") == (20, 45)
    assert usage(b'{"usage":{"prompt_tokens":1,"completion_tokens":-2}}', None) is None
    body = b"data: " + payload + b"\n\ndata: [DONE]\n"

    def good(*_):
        return httpx.Response(200, stream=httpx.ByteStream(body))

    response = metered(good, ledger, "a")(None, prompt)
    assert requests(ledger, "a")[0]["amount"] == CHAT_HOLD
    assert response.read() == body
    assert requests(ledger, "a")[0]["amount"] == 1325

    def failed(*_):
        raise httpx.ConnectError("offline")

    with pytest.raises(httpx.ConnectError):
        metered(failed, ledger, "b")(None, prompt)
    assert requests(ledger, "b")[0]["amount"] == CHAT_HOLD
    assert requests(ledger, "b")[0]["ended"] is None
    with pytest.raises(RuntimeError):
        metered(good, ledger, "c")(None, prompt)


def test_evidence_includes_failures_and_keeps_review_separate(tmp_path):
    case = STREAMING["pendulum"]
    folder = tmp_path / "run"
    folder.mkdir()
    content = b"worker"
    digest = hashlib.sha256(content).hexdigest()
    (folder / "lesson.mp4").write_bytes(content)
    bench_suite.output(
        folder / "render.json",
        {"width": 1920, "height": 1080, "channels": 1, "scenes": [{}] * 3, "video_sha256": digest},
    )
    run = dict(
        status="complete",
        submissionStatus=202,
        playlistMs=17500,
        firstSegmentMs=17700,
        firstAudioDecodedMs=18250,
        completeMs=34000,
        playingMs=18201,
        endedMs=78102,
        mode="fresh",
        language="en-IN",
        attempt=1,
        quality="high",
        pace="normal",
        audioDecoded=True,
        muted=False,
        resets=0,
        maxPlayers=1,
        maxUnmutedPlaying=1,
        width=1920,
        height=1080,
        downloadSha256=digest,
        citedScenes=3,
        waitsMs=[],
        openWaitMs=0,
    )
    charges = [
        {
            "op": op,
            "status": 200,
            "started": 0,
            "headers": 1,
            "ended": 2,
            "hold": 1,
            "amount": 1,
            "currency": "INR",
        }
        for op in ("lesson_plan",) + ("board", "saaras", "bulbul") * 3
    ]

    def summary(count=1):
        bench_suite.output(
            tmp_path / "report.json", {"passed": True, "targetSeconds": 60, "lessons": [run]}
        )
        return summarize({"pendulum": assess(tmp_path, case, charges)}, count)

    run["runningObservedAfterPlay"] = False
    assert summary()["progressiveStarts"] == 0
    run["runningObservedAfterPlay"] = True
    first = summary()
    assert first["progressiveStarts"] == 1
    assert first["automatedGoalsMet"] and not first["reviewGoalsMet"]
    assert summary(2)["extraPerPlannedBoard"] is None
    bench_suite.output(
        tmp_path / "review.json",
        dict(
            downloadSha256=digest,
            reviewedFullLesson=True,
            scientificErrors=0,
            duplicateAudioEvents=0,
        ),
    )
    assert summary()["reviewGoalsMet"]
    for key, value in {
        "maxUnmutedPlaying": 2,
        "attempt": 2,
        "citedScenes": 2,
        "downloadSha256": "changed",
        "muted": True,
    }.items():
        old = run[key]
        run[key] = value
        assert summary()["verified"] == 0
        run[key] = old
    run["waitsMs"] = [10]
    assert not summary()["allBufferFree"]
    charges.append(charges[1])
    assert summary()["extraPerPlannedBoard"] == 1 / 3
