"""HLS uploads can overlap. Only a fenced, consecutive prefix can reach a viewer."""

from threading import Event
from types import SimpleNamespace

import pytest

from chalk.control import ControlError
from chalk.worker import _publisher

LEASE = {"id": "job", "lease": "active"}


def test_uploads_overlap_but_segments_and_maps_commit_in_order():
    second = Event()
    committed = []

    def upload(data, mime):
        index = int(data)
        assert mime == "video/mp2t"
        assert index < len(committed) + 2
        if index == 0:
            assert second.wait(5), "The next upload never started"
        elif index == 1:
            assert not committed
            second.set()
        return {"storageId": str(index)}

    def commit(op, **body):
        assert op == "segment"
        committed.append(body)

    service = SimpleNamespace(upload=upload, call=commit)
    with _publisher(service, LEASE, lambda: None) as (queue, on_scene):
        for i in range(8):
            on_scene(0, {"scene": i + 1}, segment=i)
            queue(i, str(i).encode(), 2)

    assert committed == [
        {
            **LEASE,
            "index": i,
            "duration": 2,
            "file": {"storageId": str(i)},
            "cueMaps": [{"scene": i + 1}],
        }
        for i in range(8)
    ]


@pytest.mark.parametrize("failure", ["upload", "segment"])
def test_transfer_ahead_cannot_publish_across_a_failed_predecessor(failure):
    second = Event()
    attempted = []

    def upload(data, mime):
        if data == b"first":
            assert second.wait(5)
            if failure == "upload":
                raise ControlError(503)
        else:
            second.set()
        return {}

    def commit(op, **body):
        attempted.append(body["index"])
        raise ControlError(409)

    service = SimpleNamespace(upload=upload, call=commit)
    with pytest.raises(ControlError) as caught:
        with _publisher(service, LEASE, lambda: None) as (queue, _):
            queue(0, b"first", 2)
            queue(1, b"second", 2)
    assert caught.value.status == (503 if failure == "upload" else 409)
    assert attempted == ([] if failure == "upload" else [0])


def test_lease_loss_during_upload_fences_publication():
    lost = Event()

    def check():
        if lost.is_set():
            raise ControlError(409)

    def upload(data, mime):
        lost.set()
        return {}

    service = SimpleNamespace(upload=upload, call=lambda *a, **kw: pytest.fail("stale commit"))
    with pytest.raises(ControlError):
        with _publisher(service, LEASE, check) as (queue, _):
            queue(0, b"first", 2)
