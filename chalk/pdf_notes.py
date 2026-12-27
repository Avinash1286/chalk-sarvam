"""Local, bounded PDF text extraction for private Studio attachments."""

import json
import os
import subprocess
import sys
import unicodedata
from io import BytesIO

MAX_PDF = 100 * 1024 * 1024
MAX_PAGES = 1000
_MAX_TEXT = 8 * 1024 * 1024
_INVALID = "This PDF could not be read. Try exporting a new copy."
_LARGE = "This PDF is too complex. Please upload a smaller section."
_ERRORS = {
    2: "Unlock the PDF before attaching it.",
    3: "The PDF contains no pages.",
    4: _LARGE,
}


class PdfError(ValueError):
    """The message is suitable for the owner of the uploaded document."""


def parse_pdf(data: bytes) -> list[dict]:
    """Keep parser failures, diagnostics and decompression outside the API process."""
    if len(data) > MAX_PDF:
        raise PdfError("Upload a PDF of at most 100 MiB.")
    if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-4096:]:
        raise PdfError(_INVALID)
    try:
        result = subprocess.run(
            [sys.executable, "-I", __file__],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=30,
            env={k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ},
        )
    except subprocess.TimeoutExpired:
        raise PdfError(_LARGE) from None
    except OSError:
        raise PdfError(_INVALID) from None
    if result.returncode:
        raise PdfError(_ERRORS.get(result.returncode, _INVALID))
    return json.loads(result.stdout)


def _page(page, number):
    # A lecture slide can have a perfectly readable title over an entire scanned
    # diagram. Measure painted area rather than counting shared logo resources.
    area = float(page.mediabox.width * page.mediabox.height)
    shapes = 0
    image_area = 0.0
    alternate_text = False
    images = page.get("/Resources", {}).get("/XObject", {})

    def observe(operator, operands, matrix, _text):
        nonlocal shapes, image_area, alternate_text
        # Tagged PDFs can draw a ligature or consonant cluster whose actual text
        # differs from the font map that pypdf reads.
        if operator == b"BDC" and len(operands) > 1 and isinstance(operands[1], dict):
            alternate_text |= "/ActualText" in operands[1]
        if operator in (b"l", b"c", b"re"):
            shapes += 1
        elif operator == b"INLINE IMAGE" or (
            operator == b"Do"
            and operands
            and images.get(operands[0], {}).get("/Subtype") == "/Image"
        ):
            a, b, c, d = matrix[:4]
            image_area += abs(a * d - b * c)

    raw = page.extract_text(visitor_operand_before=observe)
    text = unicodedata.normalize("NFC", raw).encode("utf-8", "replace").decode()
    text = "".join(ch for ch in text if ch in "\t\n\r" or unicodedata.category(ch) != "Cc").strip()
    # Retain available text even if the page needs additional visual reading.
    broken = text.count("\ufffd") + sum(unicodedata.category(c) == "Co" for c in text)
    needs = (
        not any(c.isalnum() for c in text)
        or "\x00" in raw
        or alternate_text
        or broken * 40 > len(text)
        or shapes >= 12
        or image_area > 0.06 * area
    )
    return {"number": number, "text": text, "needsOcr": needs}


def _main():
    if sys.platform.startswith("linux"):
        import resource

        limit = 768 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(sys.stdin.buffer.read(MAX_PDF + 1)))
    if reader.is_encrypted:
        return 2
    if not reader.pages:
        return 3
    if len(reader.pages) > MAX_PAGES:
        return 4
    pages = []
    size = 0
    for number, page in enumerate(reader.pages, 1):
        row = _page(page, number)
        size += len(row["text"].encode())
        if size > _MAX_TEXT:
            return 4
        pages.append(row)
    sys.stdout.buffer.write(json.dumps(pages, ensure_ascii=False).encode())
    return 0


if __name__ == "__main__":
    sys.exit(_main())
