"""Private Sarvam Document AI Parse batches. Only a fresh claim can submit a PDF."""

import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from itertools import batched
from pathlib import Path

import httpx

if __name__ != "__main__":
    from .assets import _exclusive
    from .paid import digest
    from .pdf_notes import MAX_PDF
    from .run import RunError, _encode, _save

_BASE = "https://api.sarvam.ai/doc-ai/v1/job"
SOURCE_LANGUAGES = set(
    "hi bn ta te mr gu kn ml od pa as brx doi ks kok mai mni ne sa sat sd ur en".split()
)
_INVALID = "Sarvam Vision returned incomplete or invalid page data."
_UNSETTLED = "Check the private Sarvam Vision receipt before any further submission."


def _split():
    """Run with isolated imports and no worker environment or provider keys."""
    if sys.platform.startswith("linux"):
        import resource

        limit = 768 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(BytesIO(sys.stdin.buffer.read()))
    writer = PdfWriter()
    for number in sys.argv[1:]:
        # Omit links to other pages, actions and private document metadata.
        writer.add_page(
            reader.pages[int(number) - 1], excluded_keys=("/B", "/Annots", "/AA", "/Metadata")
        )
    stream = BytesIO()
    writer.write(stream)
    if stream.tell() > 100 * 1024 * 1024:
        sys.exit(1)
    sys.stdout.buffer.write(stream.getbuffer())


def _subset(data, numbers):
    try:
        result = subprocess.run(
            [sys.executable, "-I", __file__, *map(str, numbers)],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=45,
            check=True,
            env={k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ},
        )
        return result.stdout
    except (subprocess.SubprocessError, OSError):
        raise RunError("Unable to prepare scanned pages. Try a smaller PDF.") from None


def _request(client, path, *, check, **params):
    if check:
        check()
    method = "POST" if path == "parse" else "GET"
    try:
        with client.stream(method, f"{_BASE}/{path}", **params) as response:
            if not response.is_success:
                raise RunError(f"Sarvam Vision HTTP {response.status_code}. No retry was sent.")
            raw = bytearray()
            for chunk in response.iter_bytes(65536):
                if len(raw) + len(chunk) > 16 * 1024 * 1024:
                    raise RunError("Sarvam Vision response was too large.")
                raw.extend(chunk)
            if client.headers["api-subscription-key"].encode() in raw:
                raise RunError("Cannot safely store this Sarvam Vision response.")
            return bytes(raw), response.headers.get("retry-after", "2")
    except httpx.HTTPError:
        raise RunError("Sarvam Vision connection interrupted. Check the saved job.") from None


def _results(client, job, check):
    deadline = time.monotonic() + 300
    while True:
        raw, delay = _request(client, f"{job}/status", check=check)
        status = json.loads(raw)
        if status["job_id"] != job:
            raise RunError(_INVALID)
        if status["status"] == "completed" and not status.get("usage", {}).get("pages_failed"):
            return _request(client, f"{job}/results", check=check)[0]
        if status["status"] not in ("pending", "running"):
            raise RunError(_INVALID)
        pause = max(1, int(delay))
        if time.monotonic() + pause > deadline:
            raise RunError("Sarvam Vision still processing. Resume to check the accepted job.")
        time.sleep(pause)


def _pages(raw, job, numbers):
    result = json.loads(raw)
    (document,) = result["documents"]
    if (
        result["job_id"] != job
        or result["type"] != "digitise"
        or result["status"] != "completed"
        or result.get("usage", {}).get("pages_failed")
        or document.get("partial")
        or document["page_count"] != len(numbers)
    ):
        raise RunError(_INVALID)
    ordered = sorted(document["pages"], key=lambda page: page["page_num"])
    output = {}
    for offset, (page, number) in enumerate(zip(ordered, numbers, strict=True), 1):
        if page["page_num"] != offset or page.get("status") in ("failed", "rejected"):
            raise RunError(_INVALID)
        blocks = []
        for block in sorted(page["blocks"], key=lambda item: item["reading_order"]):
            text = block["text"].strip()
            if not text:
                continue
            x1, y1, x2, y2 = block["bbox_norm"]
            if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
                raise RunError(_INVALID)
            blocks.append({"text": text, "box": [x1, y1, x2, y2]})
        if blocks:
            output[number] = {
                "number": number,
                "text": "\n".join(block["text"] for block in blocks),
                "needsOcr": False,
                "blocks": blocks,
            }
    return output


def _batch(directory, client, data, source, numbers, language, check):
    fields = {"language": language, "output_format": "json", "content_type": "mixed"}
    identity = _encode({"source_sha256": source, "pages": numbers, "fields": fields})
    path = directory / "receipt.json"
    response = directory / "response.bin"
    if directory.exists():
        receipt = json.loads(path.read_bytes())
        if (
            receipt["request_sha256"] != digest(identity)
            or (directory / "request.json").read_bytes() != identity
            or receipt["status"] not in ("accepted", "complete")
        ):
            raise RunError(_UNSETTLED)
    else:
        pdf = _subset(data, numbers)
        if check:
            check()
        directory.mkdir(mode=0o700)
        # Stable across worker replacements when the per-document directory name is stable.
        key = digest(directory.parent.name.encode() + identity)
        receipt = {
            "request_sha256": digest(identity),
            "pdf_sha256": digest(pdf),
            "idempotency_key": key,
            "status": "submitted",
        }
        _save(directory / "request.json", identity)
        _save(path, _encode(receipt))
        try:
            raw, _ = _request(
                client,
                "parse",
                check=check,
                headers={"Idempotency-Key": key},
                files={"file": ("pages.pdf", pdf, "application/pdf")},
                data=fields,
            )
            job = json.loads(raw)["job_id"]
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", job):
                raise RunError(_INVALID)
            receipt.update(job_id=job, status="accepted")
        finally:
            if receipt["status"] == "submitted":
                receipt["status"] = "unknown"
            _save(path, _encode(receipt))

    job = receipt["job_id"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", job):
        raise RunError(_UNSETTLED)
    if receipt["status"] == "complete":
        raw = response.read_bytes()
        if digest(raw) != receipt["response_sha256"]:
            raise RunError(_UNSETTLED)
        return _pages(raw, job, numbers)

    raw = _results(client, job, check)
    pages = _pages(raw, job, numbers)
    _save(response, raw)
    receipt.update(status="complete", response_sha256=digest(raw))
    _save(path, _encode(receipt))
    return pages


def parse_scans(
    data: bytes,
    pages: list[dict],
    language: str,
    root: Path,
    api_key: str,
    *,
    check=None,
    transport=None,
) -> list[dict]:
    """Read only flagged pages. Keep a stable, owner-specific root for the document."""
    selected = [page["number"] for page in pages if page["needsOcr"]]
    if not selected:
        return list(pages)
    if not api_key or not api_key.isascii() or not api_key.isprintable() or " " in api_key:
        raise RunError("Configure the Sarvam API key on the worker.")
    if language != "indic" and language not in {f"{code}-IN" for code in SOURCE_LANGUAGES}:
        raise RunError("Choose a supported document language.")
    if not 0 < len(data) <= MAX_PDF or [p["number"] for p in pages] != list(
        range(1, len(pages) + 1)
    ):
        raise RunError("Invalid PDF page selection.")
    source = digest(data)

    def read(group):
        return _batch(root / f"vision-{group[0]:04}", client, data, source, group, language, check)

    extracted = {}
    try:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (
            _exclusive(root, ".vision.lock"),
            httpx.Client(
                headers={"api-subscription-key": api_key, "accept-encoding": "identity"},
                transport=transport,
                timeout=httpx.Timeout(60, connect=10),
                trust_env=False,
                follow_redirects=False,
            ) as client,
            ThreadPoolExecutor(max_workers=3) as pool,
        ):
            # Do not keep scheduling paid calls after a batch fails.
            for groups in batched(batched(selected, 20), 3):
                if check:
                    check()
                for part in pool.map(read, groups):
                    extracted.update(part)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
        raise RunError(_UNSETTLED) from None
    # Leave a blank scan flagged and preserve any text extracted locally.
    return [extracted.get(p["number"], p) for p in pages]


if __name__ == "__main__":
    _split()
