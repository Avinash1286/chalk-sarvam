import hashlib

import pytest

from showcase import tourpack


def test_tour_package_is_all_or_nothing_and_private_files_stay_out(tmp_path, monkeypatch):
    source = tmp_path / "source"
    site = tmp_path / "site"
    source.mkdir()
    (site / "media").mkdir(parents=True)
    (site / "media/catalog.json").write_text("{}")
    movies = ["a.mp4", "b.mp4"]
    monkeypatch.setattr(
        tourpack, "TOURS", {name: hashlib.sha256(name.encode()).hexdigest() for name in movies}
    )
    (source / "other.mp4").write_bytes(b"private")
    (source / movies[0]).write_bytes(movies[0].encode())
    (source / movies[1]).write_bytes(b"unverified")
    with pytest.raises(ValueError, match="Unreviewed"):
        tourpack.publish_tours(source, site)
    assert not (site / "demo").exists()
    (source / movies[1]).write_bytes(movies[1].encode())
    tourpack.publish_tours(source, site)
    assert sorted(p.name for p in (site / "demo").iterdir()) == movies
    (site / "demo/stale.mp4").touch()
    with pytest.raises(ValueError, match="Unexpected"):
        tourpack.publish_tours(source, site)
