"""Transient geometry reuse never substitutes one painted source for another."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from shutil import copyfile

import numpy as np
import pytest

from chalk.animation import ink_handoff, ownership, pixel_cache
from chalk.animation.annotation import inspect_ownership
from chalk.animation.checks import _hash
from chalk.storyboard.core import json_hash
from chalk.storyboard.measurement import _inspect
from tests.test_v15_ownership import _dot, _measured


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(ink_handoff, "_pending", OrderedDict())


def _inputs(tmp_path):
    scene = tmp_path / "assets" / "s01"
    source = scene / "image-original"
    source.mkdir(parents=True)
    board, png = _dot(source)
    paint = scene / "image" / "board.png"
    paint.parent.mkdir()
    copyfile(png, paint)
    return board, png, paint


def _canonical(regions, root):
    return json_hash(
        [
            dict(r, mask=Path(r["mask"]).relative_to(root).as_posix()) if r.get("mask") else r
            for r in regions
        ]
    )


@pytest.mark.parametrize("guided", [False, True])
def test_renderer_consumes_verified_measurement_once_across_threads(tmp_path, monkeypatch, guided):
    board, png, paint = _inputs(tmp_path)
    annotation = _measured(board) if guided else None
    initial = _inspect(board, png, annotation=annotation)
    assert initial["outcome"] == "ok" and not initial["png"].exists()
    initial["ownership"]["warnings"].append("mutated outside the cache")
    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as pool:
        patch.setattr(ownership, "map_board", lambda *a, **kw: pytest.fail("duplicate inspection"))
        warm = tmp_path / "warm"
        image, regions, evidence = pool.submit(
            ownership.assign, board, paint, warm, annotation=annotation, selector_attempted=guided
        ).result()
    assert not ink_handoff._pending
    assert image.read_bytes() == paint.read_bytes()
    assert {r["id"]: _hash(Path(r["mask"])) for r in regions if r.get("mask")} == evidence[
        "mask_hashes"
    ]
    _, checks = inspect_ownership(image, regions, warm)
    assert checks["final_source_identity"] and checks["all_source_ink_owned"]
    cold = tmp_path / "cold"
    _, expected, report = ownership.assign(
        board, paint, cold, annotation=annotation, selector_attempted=guided
    )
    assert _canonical(regions, warm) == _canonical(expected, cold)
    assert json_hash(evidence) == json_hash(report)


def test_unapproved_geometry_reuses_only_immutable_pixels(tmp_path, monkeypatch):
    board, png, paint = _inputs(tmp_path)
    board["scene"]["claims_risk"] = "high"
    assert _inspect(board, png)["outcome"] == "needs_selector"
    entry = next(iter(ink_handoff._pending.values()))
    assert not entry.files and not entry.evidence
    previous = next(v for k, (v, _) in entry.pixels if k[0] == "native")
    original = ownership.map_board

    def verify(board, image, *args, **kwargs):
        assert not pixel_cache.ocr_cache()
        source = pixel_cache.board(image)
        assert source is previous
        with pytest.raises(ValueError):
            source.rgb().setflags(write=True)
        return original(board, image, *args, **kwargs)

    monkeypatch.setattr(ownership, "map_board", verify)
    _, _, evidence = ownership.assign(
        board, paint, tmp_path / "encode", annotation=_measured(board)
    )
    assert evidence["method"] == "selector"


def test_handoff_requires_identical_inputs_and_clean_destination(tmp_path):
    board, png, paint = _inputs(tmp_path)
    annotation = _measured(board)
    assert _inspect(board, png, annotation=annotation)["outcome"] == "ok"
    scene = paint.parent.parent
    key, cached = ink_handoff.take(scene, board, paint)
    assert cached and cached.evidence
    changed = deepcopy(board)
    changed["scene"]["heading_layout"] = "left"
    assert ink_handoff.take(scene, changed, paint)[0] != key
    assert ink_handoff.take(tmp_path / "other", board, paint)[0] != key
    altered = dict(annotation, artwork_ok=False)
    assert ink_handoff.restore(cached, paint, altered, None, False) is None
    assert ink_handoff.restore(cached, paint, annotation, {"findings": []}, False) is None
    (paint.parent / "existing").touch()
    assert ink_handoff.restore(cached, paint, annotation, None, False) is None
    paint.write_bytes(paint.read_bytes() + b"x")
    assert ink_handoff.take(scene, board, paint)[0] != key


def test_retention_eviction_prefers_verified_masks_and_respects_byte_limit(monkeypatch):
    monkeypatch.setattr(ink_handoff, "_MAX_BYTES", 10)
    monkeypatch.setattr(ink_handoff, "_MAX_SCENES", 2)
    masks = ink_handoff._Entry(3, evidence=b"abc")
    pixels = ink_handoff._Entry(6, pixels=(np.zeros(6, dtype=np.uint8),))
    ink_handoff._offer((1,), masks)
    ink_handoff._offer((2,), pixels)
    ink_handoff._offer((3,), pixels)
    assert list(ink_handoff._pending) == [(1,), (3,)]
    ink_handoff._offer((4,), ink_handoff._Entry(11))
    assert (4,) not in ink_handoff._pending
    ink_handoff._offer((5,), ink_handoff._Entry(9))
    assert list(ink_handoff._pending) == [(5,)]
