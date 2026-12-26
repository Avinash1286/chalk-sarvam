import json

import httpx
import pytest

from chalk.paid import STT, TTS, exchange
from chalk.run import RunError

KEY = "secret-for-test-only"


@pytest.mark.parametrize("failure", ["timeout", "echo", 302, 400, 401, 429, 500])
def test_uncertain_or_failed_sarvam_receipts_never_repeat(tmp_path, failure):
    operation = tmp_path / "call"
    calls = []

    def reply(request):
        calls.append(request)
        assert request.headers["api-subscription-key"] == KEY
        assert request.content == (operation / "request.json").read_bytes()
        assert json.loads((operation / "receipt.json").read_bytes())["status"] == "submitted"
        if failure == "timeout":
            raise httpx.ConnectTimeout("timeout")
        if failure == "echo":
            return httpx.Response(200, json={"secret": KEY})
        return httpx.Response(failure, headers={"Location": "https://other.invalid/"})

    with httpx.Client(transport=httpx.MockTransport(reply), follow_redirects=True) as client:
        for _ in range(2):
            with pytest.raises(RunError):
                exchange(operation, client=client, key=KEY, url=TTS, body={"text": "test"})
    assert len(calls) == 1
    assert all(KEY.encode() not in f.read_bytes() for f in operation.iterdir())
    status = json.loads((operation / "receipt.json").read_bytes())["status"]
    assert status == ("rejected" if failure in (400, 401, 429) else "unknown")


@pytest.mark.parametrize(
    "change", ["body", "audio", "response.bin", "request.json", "input.wav", "receipt.json"]
)
def test_cache_binds_request_audio_and_response(tmp_path, change):
    calls = []

    def reply(request):
        calls.append(request)
        return httpx.Response(200, content=b"transcript")

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        operation = tmp_path / "transcribe"
        args = {
            "client": client,
            "key": KEY,
            "url": STT,
            "body": {"mode": "transcribe"},
            "audio": b"private audio",
        }
        assert exchange(operation, **args) == exchange(operation, **args) == b"transcript"
        if change == "body":
            args["body"] = {"mode": "other"}
        elif change == "audio":
            args["audio"] = b"another take"
        else:
            (operation / change).write_bytes(b"wrong")
        with pytest.raises(RunError):
            exchange(operation, **args)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "url",
    [
        "http://api.sarvam.ai/text-to-speech",
        "https://api.sarvam.ai.invalid/",
        "https://example.org/",
    ],
)
def test_no_key_to_unapproved_endpoints(tmp_path, url):
    with httpx.Client(transport=httpx.MockTransport(lambda request: pytest.fail())) as client:
        with pytest.raises(RunError):
            exchange(tmp_path / "call", client=client, key=KEY, url=url, body={})
    assert not list(tmp_path.iterdir())
