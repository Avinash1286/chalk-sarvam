import json
import stat
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

import pytest
from PIL import Image

from chalk import assets, bundle, speech
from chalk.run import RunError, _encode


@pytest.fixture
def lesson(tmp_path):
    run = tmp_path / "source"
    scene = run / "assets" / "s01"
    (scene / "image").mkdir(parents=True)
    Image.new("RGB", (16, 9), "white").save(scene / "image" / "board.png")
    for name in assets.ARTIFACTS:
        if name.endswith(".json"):
            (scene / name).write_bytes(_encode({"id": "s01"}))
    (scene / "narration.wav").write_bytes(speech.write_wav(bytes(4800)))
    assets._commit_scene(scene, {"duration_samples": 2400, "coverage": 1, "words": ["One"]})
    assets._assemble(run / "assets", [{"scene_plan": {"id": "s01"}}], {})
    mapping = {"s01": {"signature": "a" * 64, "assignment": {"g001": "s01-b01"}}}
    (run / "assignment.json").write_bytes(_encode(mapping))
    for extra in (run / ".env", run / "review.json", scene / "image" / "receipt.json"):
        extra.write_bytes(b"private value")
    return run


def _entries(raw):
    with ZipFile(BytesIO(raw)) as zipped:
        return {name: zipped.read(name) for name in zipped.namelist()}


def _zip(entries, compression=ZIP_STORED):
    raw = BytesIO()
    with ZipFile(raw, "w", compression=compression) as zipped:
        for name, content in entries:
            zipped.writestr(name, content)
    return raw.getvalue()


@pytest.mark.parametrize("reviewed", [False, True])
def test_private_repeatable_round_trip(lesson, reviewed):
    raw = bundle.pack(lesson, reviewed=reviewed)
    (lesson / "assets" / "lesson.wav").touch()
    assert raw == bundle.pack(lesson, reviewed=reviewed)
    assert b"private value" not in raw
    expected = {"assets/manifest.json", "assets/lesson.wav"}
    expected.update(f"assets/s01/{name}" for name in assets.ARTIFACTS)
    if reviewed:
        expected.add("review.json")
    assert _entries(raw).keys() == expected
    target = lesson.parent / "worker"
    review = bundle.unpack(raw, target)
    assert review == (target / "review.json" if reviewed else None)
    for name in expected:
        source = lesson / ("assignment.json" if name == "review.json" else name)
        assert (target / name).read_bytes() == source.read_bytes()


@pytest.mark.parametrize(
    "extra", ["../escaped", "/tmp/escaped", "assets\\..\\escaped", "assets/receipt.json"]
)
def test_never_extract_outside_the_allowlist(lesson, extra):
    files = _entries(bundle.pack(lesson))
    files[extra] = b"untrusted"
    with pytest.raises(RunError):
        bundle.unpack(_zip(files.items()), lesson.parent / "worker")
    assert list(lesson.parent.iterdir()) == [lesson]


def test_reject_duplicate_link_and_compressed_members(lesson):
    files = _entries(bundle.pack(lesson))
    name = "assets/lesson.wav"
    link = ZipInfo(name)
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.warns(UserWarning, match="Duplicate name"):
        duplicate = _zip([*files.items(), (name, files[name])])
    compressed = _zip(files.items(), ZIP_DEFLATED)
    linked = _zip([(link if k == name else k, v) for k, v in files.items()])
    for raw in (duplicate, compressed, linked):
        with pytest.raises(RunError):
            bundle.unpack(raw, lesson.parent / "worker")


@pytest.mark.parametrize("error", ["asset", "audio", "missing", "review", "order", "truncated"])
def test_failed_check_leaves_no_partial_output(lesson, error):
    files = _entries(bundle.pack(lesson, reviewed=True))
    if error == "asset":
        files["assets/s01/image/board.png"] = b"changed"
    elif error == "audio":
        files["assets/lesson.wav"] = b"broken"
    elif error == "missing":
        del files["assets/s01/director.json"]
    elif error == "review":
        files["review.json"] = b'{"s01":null}'
    elif error == "order":
        doc = json.loads(files["assets/manifest.json"])
        doc["scenes"][0]["id"] = "../s01"
        files["assets/manifest.json"] = _encode(doc)
    raw = _zip(files.items())
    with pytest.raises(RunError):
        bundle.unpack(raw[:-1] if error == "truncated" else raw, lesson.parent / "worker")
    assert list(lesson.parent.iterdir()) == [lesson]


def test_keep_existing_worker_files_and_reject_linked_sources(lesson):
    raw = bundle.pack(lesson)
    with pytest.raises(RunError, match="fresh"):
        bundle.unpack(raw, lesson)
    assert (lesson / ".env").read_bytes() == b"private value"
    (lesson / "alias.wav").hardlink_to(lesson / "assets" / "lesson.wav")
    with pytest.raises(RunError):
        bundle.pack(lesson)


def test_transfer_cap_includes_zip_directory(lesson, monkeypatch):
    raw = bundle.pack(lesson)
    monkeypatch.setattr(bundle, "MAX_BYTES", len(raw) - 1)
    with pytest.raises(RunError):
        bundle.pack(lesson)
    with pytest.raises(RunError):
        bundle.unpack(raw, lesson.parent / "worker")
