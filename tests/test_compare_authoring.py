"""The authoring benchmark only inspects committed local evidence."""

import json
import os
import sys

import pytest

from scripts.compare_authoring import browser, cohort, main


def write(path, value, ms=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf8")
    if ms is not None:
        stamp = 1_700_000_000_000_000_000 + ms * 1_000_000
        os.utime(path, ns=(stamp, stamp))


def call(path, elapsed, *, status="complete", cache=None):
    write(path / "receipt.json", dict(status=status, elapsed_ms=elapsed, model="private-model"))
    if cache is not None:
        write(
            path / "usage.json",
            {
                "usage": dict(
                    prompt_tokens=100,
                    completion_tokens=25,
                    prompt_tokens_details=dict(cached_tokens=cache),
                )
            },
        )


def run(root):
    write(root / "brief.json", dict(topic="private-topic", seconds=60))
    write(root / "request.json", {"secret": "private-key"}, 0)
    call(root, 90, cache=0)
    call(root / "plan-correction", 30, cache=20)
    call(root / "assets/s01/direction", 100, cache=60)
    call(root / "assets/s02/direction", 1500, cache=40)
    return root / "assets/s01"


def test_parallel_work_is_not_added_to_the_critical_path(tmp_path):
    screen = run(tmp_path)
    call(screen / "direction-correction", 60, cache=80)
    call(tmp_path / "assets/review", 500)
    call(tmp_path / "assets/correct-script", 200)
    call(screen / "design", 20)
    call(screen / "image-original", 310)
    call(screen / "upload", 120)
    call(screen / "image-edit", 250)
    call(screen / "select", 40, cache=50)
    call(screen / "select-correction", 15, status="unknown")
    call(screen / "bulbul/chunk-01", 100)
    call(screen / "bulbul/chunk-02", 20)
    call(screen / "saaras/chunk-01", 30)
    write(screen / "image-original/request.json", {}, 320)
    write(screen / "bulbul/chunk-01/request.json", {}, 322)
    write(screen / "timing.json", {}, 480)
    write(screen / "selectors.json", {}, 1100)
    write(screen / "manifest.json", {}, 1120)
    write(
        tmp_path / "render.json",
        dict(scenes=[dict(id="s01", prepare_seconds=1.05, encode_seconds=0.43)]),
    )
    report = cohort([tmp_path], {})
    stages = report["stage_totals"]
    assert stages["authoring"]["calls"] == 8
    assert stages["authoring"]["corrections"] == 3
    assert stages["authoring"]["cache_pct"] == 40
    assert stages["authoring"]["cache_reports"] == 5
    assert stages["authoring"]["correction_ms"] == 290
    assert stages["direction"]["initial_calls"] == 2
    assert stages["select"]["unfinished"] == 1
    assert stages["image"]["corrections"] == 1
    assert report["last_branch"] == {"board": 1}
    assert report["median_ms"] == dict(
        plan=120,
        direction=160,
        design=20,
        author_to_release=320,
        voice_branch=160,
        board_branch=780,
        scene_ready=1120,
        prepare=1050,
        encode=430,
        image=560,
        upload=120,
        select=55,
        bulbul=120,
        saaras=30,
    )


def test_cli_groups_chrome_without_disclosing_logs(tmp_path, capsys, monkeypatch):
    before = tmp_path / "generated-private-run"
    run(before)
    run(tmp_path / "after/second")
    browser_file = tmp_path / "results.json"
    write(
        browser_file,
        dict(
            id="private-run",
            firstPublished=7000,
            complete=9999,
            status="private-status",
            media=dict(playing=8000, waitsMs=[], audioSeen="private-error"),
        ),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "compare",
            "--before",
            str(before),
            str(before),
            "--after",
            str(tmp_path / "after"),
            "--chrome",
            str(browser_file),
        ],
    )
    main()
    output = capsys.readouterr().out
    assert "private-" not in output and str(tmp_path) not in output
    data = json.loads(output)
    assert data["before"]["runs"] == 1
    assert data["before"]["lessons"][0]["chrome"] == dict(
        firstPublished=7000, playing=8000, waits=0, wait_ms=0, complete=9999
    )
    assert "chrome_playing" not in data["after"]["samples"]


def test_dropped_request_and_absent_media_are_not_zero_latency(tmp_path):
    run(tmp_path)
    call(tmp_path / "assets/s01/direction-correction", None, status="unknown")
    r = cohort([tmp_path], browser([]))
    assert "direction" not in r["median_ms"] and "select" not in r["median_ms"]
    assert r["last_branch"] == {}
    assert r["stage_totals"]["direction"]["unfinished"] == 1
    with pytest.raises(ValueError):
        cohort([tmp_path / "missing"], {})


def test_review_at_real_frame_offsets_only_counts_unplanned_repeats(tmp_path):
    first = run(tmp_path)
    write(
        tmp_path / "render.json",
        dict(
            fps=25,
            scenes=[
                dict(id="s01", frame_count=315, events=[dict(end_frame=181)]),
                dict(id="s02", frame_count=250, events=[dict(end_frame=200)]),
            ],
        ),
    )
    words = [
        dict(text="private-voice", start_sample=2400, source="saaras"),
        dict(text="private-voice", start_sample=6000, source="saaras"),
        dict(text="carbon", start_sample=24000, source="interpolated"),
        dict(text="dioxide", start_sample=32000, source="interpolated"),
    ]
    for folder in [first, first.parent / "s02"]:
        write(folder / "timing.json", dict(sample_rate=24000, words=words))
        write(folder / "observations.json", words if folder == first else [*words, words[-1]])
    report = cohort([tmp_path], {})
    rows = report["lessons"][0]["review"]
    assert rows[0]["possible_extra_repeats"] == 0
    assert rows[1] == dict(
        scene=2,
        start_ms=12600,
        after_last_reveal_ms=2000,
        possible_extra_repeats=1,
        check_speech_ms=[13600],
    )
    assert rows[0]["after_last_reveal_ms"] == 5360
    assert "private-" not in json.dumps(report)
    (first / "observations.json").unlink()
    assert "possible_extra_repeats" not in cohort([tmp_path], {})["lessons"][0]["review"][0]
