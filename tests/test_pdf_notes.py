import subprocess
from io import BytesIO

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from chalk import pdf_notes
from chalk.pdf_notes import PdfError, parse_pdf


def _bytes(writer):
    stream = BytesIO()
    writer.write(stream)
    return stream.getvalue()


def digital_pdf(*texts: str, graphics: bytes = b"") -> bytes:
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject(k): NameObject(v)
            for k, v in {
                "/Type": "/Font",
                "/Subtype": "/Type1",
                "/BaseFont": "/Helvetica",
                "/Encoding": "/WinAnsiEncoding",
            }.items()
        }
    )
    for text in texts:
        page = writer.add_blank_page(width=595, height=842)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        content = DecodedStreamObject()
        encoded = text.encode("cp1252").hex().encode()
        content.set_data(b"BT /F1 12 Tf 40 770 Td <" + encoded + b"> Tj ET\n" + graphics)
        page[NameObject("/Contents")] = writer._add_object(content)
    return _bytes(writer)


def test_keep_physical_pages_including_gaps():
    text = "Caf\xe9. Light \xd7 time = distance (in a vacuum)."
    assert parse_pdf(digital_pdf(text, "", "End")) == [
        {"number": 1, "text": text, "needsOcr": False},
        {"number": 2, "text": "", "needsOcr": True},
        {"number": 3, "text": "End", "needsOcr": False},
    ]


def test_raster_with_readable_caption_and_grid():
    image = b" cm BI /W 1 /H 1 /BPC 8 /CS /G ID \x01 EI Q\n"
    for drawing, needs in [
        (b"q 500 0 0 720 0 0" + image, True),
        (b"q 20 0 0 20 0 0" + image, False),
        (b"10 10 25 25 re S\n" * 15, True),
        (b"/Span << /ActualText <FEFF0927094D092F093E> >> BDC EMC", True),
    ]:
        (page,) = parse_pdf(digital_pdf("An image caption", graphics=drawing))
        assert page["text"] == "An image caption"
        assert page["needsOcr"] is needs


@pytest.mark.parametrize("data", [b"", b"secret", b"%PDF-1.7\nsecret\n%%EOF"])
def test_invalid_data(data, caplog):
    with pytest.raises(PdfError, match="could not be read"):
        parse_pdf(data)
    assert "secret" not in caplog.text


def test_no_pages_or_encrypted():
    writer = PdfWriter()
    with pytest.raises(PdfError, match="no pages"):
        parse_pdf(_bytes(writer))
    writer.add_blank_page(width=256, height=256)
    writer.encrypt("demo")
    with pytest.raises(PdfError, match="Unlock"):
        parse_pdf(_bytes(writer))


def test_timeout_and_size_limits(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("private", 30)

    monkeypatch.setattr(subprocess, "run", timeout)
    pdf = digital_pdf("private")
    with pytest.raises(PdfError, match="smaller section"):
        parse_pdf(pdf)
    monkeypatch.setattr(pdf_notes, "MAX_PDF", 10)
    with pytest.raises(PdfError, match="100 MiB"):
        parse_pdf(pdf)
