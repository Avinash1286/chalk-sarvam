"""No paid calls. Exercise real PDF selection and the async Document AI HTTP contract."""

import json
from io import BytesIO

import httpx
import pytest
from pypdf import PdfReader, PdfWriter

from chalk import document_vision as vision
from chalk.run import RunError

KEY = "only-a-synthetic-test-secret"


def _notes(count):
    writer = PdfWriter()
    for index in range(1, count + 1):
        writer.add_blank_page(400 + index, 500)
    writer.add_metadata({"/Title": "Private title"})
    stream = BytesIO()
    writer.write(stream)
    pages = [{"number": n, "text": "", "needsOcr": True} for n in range(1, count + 1)]
    return stream.getvalue(), pages


def _results(job, numbers):
    pages = [
        {
            "page_num": i,
            "status": "completed",
            "blocks": [
                {"reading_order": 2, "text": str(n), "bbox_norm": [0, 0.3, 1, 0.5]},
                {"reading_order": 1, "text": "शीर्षक", "bbox_norm": [0.2, 0, 0.75, 0.2]},
            ],
        }
        for i, n in enumerate(numbers, 1)
    ]
    return {
        "job_id": job,
        "status": "completed",
        "type": "digitise",
        "documents": [{"page_count": len(pages), "pages": pages[::-1]}],
    }


def test_nonconsecutive_pages_parallel_batches_and_replay(tmp_path):
    data, pages = _notes(23)
    pages[4].update(needsOcr=False, text="Private title")
    pages[7].update(needsOcr=False, text="Already readable")
    jobs = {}

    def send(request):
        assert request.url.host == "api.sarvam.ai"
        assert request.headers["api-subscription-key"] == KEY
        if request.method == "POST":
            assert request.url.path == "/doc-ai/v1/job/parse"
            content = request.content
            assert b'name="file"; filename="pages.pdf"' in content
            assert b'name="language"\r\n\r\nhi-IN' in content
            assert b'name="content_type"\r\n\r\nmixed' in content
            assert b'name="output_format"\r\n\r\njson' in content
            job = request.headers["Idempotency-Key"]
            reader = PdfReader(
                BytesIO(content[content.index(b"%PDF-") : content.index(b"%%EOF") + 5])
            )
            assert not reader.metadata.title
            assert job not in jobs
            jobs[job] = [int(page.mediabox.width) - 400 for page in reader.pages]
            return httpx.Response(201, json={"job_id": job, "status": "pending"})
        job, operation = request.url.path.split("/")[-2:]
        if operation == "status":
            return httpx.Response(200, json={"job_id": job, "status": "completed"})
        assert operation == "results"
        return httpx.Response(200, json=_results(job, jobs[job]))

    args = (data, pages, "hi-IN", tmp_path, KEY)
    result = vision.parse_scans(*args, transport=httpx.MockTransport(send))
    assert sorted(map(len, jobs.values())) == [1, 20]
    assert sorted(n for group in jobs.values() for n in group) == [
        n for n in range(1, 24) if n not in (5, 8)
    ]
    for i, page in enumerate(result, 1):
        assert page["number"] == i and not page["needsOcr"]
        if i in (5, 8):
            assert page == pages[i - 1]
        else:
            assert page["blocks"][0] == {"text": "शीर्षक", "box": [0.2, 0, 0.75, 0.2]}
            assert page["text"] == f"शीर्षक\n{i}"
    offline = httpx.MockTransport(lambda _: pytest.fail("cache miss"))
    assert vision.parse_scans(*args, transport=offline) == result
    next(tmp_path.rglob("response.bin")).write_bytes(b"changed")
    with pytest.raises(RunError):
        vision.parse_scans(*args, transport=offline)


@pytest.mark.parametrize("failure", ["timeout", "secret", "redirect", "invalid"])
def test_never_repeat_unsettled_submission(tmp_path, failure):
    requests = []

    def send(request):
        requests.append(request)
        assert (
            json.loads(next(tmp_path.rglob("receipt.json")).read_bytes())["status"] == "submitted"
        )
        if failure == "timeout":
            raise httpx.ReadTimeout(KEY)
        if failure == "redirect":
            return httpx.Response(302, headers={"Location": "https://example.invalid"})
        return httpx.Response(201, json={"job_id": KEY if failure == "secret" else "../invalid"})

    args = (*_notes(1), "en-IN", tmp_path, KEY)
    for _ in range(2):
        with pytest.raises(RunError) as err:
            vision.parse_scans(*args, transport=httpx.MockTransport(send))
        assert KEY not in str(err.value)
    assert len(requests) == 1
    assert all(KEY.encode() not in f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())


def test_resume_after_timeout_reuses_accepted_job(tmp_path, monkeypatch):
    paths = []
    delays = []
    monkeypatch.setattr(vision.time, "sleep", delays.append)

    def send(request):
        paths.append(request.url.path.rsplit("/", 1)[-1])
        if len(paths) == 3:
            raise httpx.ReadTimeout("Interrupted")
        if paths[-1] == "results":
            return httpx.Response(200, json=_results("job-1", [1]))
        return httpx.Response(
            200,
            headers={"Retry-After": "3"},
            json={"job_id": "job-1", "status": "running" if len(paths) < 3 else "completed"},
        )

    args = (*_notes(1), "ne-IN", tmp_path, KEY)
    transport = httpx.MockTransport(send)
    with pytest.raises(RunError):
        vision.parse_scans(*args, transport=transport)
    vision.parse_scans(*args, transport=transport)
    assert delays == [3]
    assert paths == ["parse", "status", "status", "status", "results"]


def test_digital_only_and_cancelled_jobs_make_no_calls(tmp_path):
    data, pages = _notes(1)
    offline = httpx.MockTransport(lambda _: pytest.fail("unnecessary submission"))

    def cancel():
        raise RunError("Cancelled")

    with pytest.raises(RunError, match="Cancelled"):
        vision.parse_scans(data, pages, "en-IN", tmp_path, KEY, check=cancel, transport=offline)
    pages[0]["needsOcr"] = False
    assert vision.parse_scans(data, pages, "en-IN", tmp_path, "", transport=offline) == pages


@pytest.mark.parametrize("bad", ["duplicate", "partial", "box", "foreign"])
def test_reject_unreliable_source_links(bad):
    result = _results("job", [3, 8])
    doc = result["documents"][0]
    if bad == "duplicate":
        doc["pages"][0]["page_num"] = 1
    elif bad == "partial":
        doc["partial"] = True
    elif bad == "box":
        doc["pages"][0]["blocks"][0]["bbox_norm"][0] = -0.1
    else:
        result["job_id"] = "different"
    with pytest.raises(RunError):
        vision._pages(json.dumps(result).encode(), "job", [3, 8])
