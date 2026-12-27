"""Private PDF library. Keep storage references on the server."""

import json
import unicodedata
from urllib.parse import unquote

from fastapi import Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool

from .document_vision import SOURCE_LANGUAGES
from .lesson import Contract, StudyMaterial
from .pdf_notes import MAX_PDF, PdfError, parse_pdf
from .run import _encode


def _title(header):
    name = unquote(header).replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if not unicodedata.category(c).startswith("C"))
    return name.strip()[:120] or "Study notes.pdf"


def _save_notes(service, owner, title, data):
    try:
        pages = parse_pdf(data)
    except PdfError as exc:
        raise HTTPException(422, str(exc)) from None
    return service.call(
        "putDocument",
        owner=owner,
        title=title,
        pages=len(pages),
        pdf=service.upload(data, "application/pdf"),
        parsed=service.upload(_encode(pages), "application/json"),
    )


class AnalysisRequest(Contract):
    language: str


def snapshot(service, row):
    if row.get("analysis"):
        return json.loads(b"".join(service.chunks(row["analysis"])))
    return {"pages": json.loads(b"".join(service.chunks(row["parsed"])))}


def material(service, owner, brief):
    """Resolve only owner-bound references. Page filters apply to every cited excerpt."""
    selection = brief.study
    row = service.call("document", owner=owner, id=selection.document)
    if row["status"] != "ready":
        raise HTTPException(409, "Finish analyzing these notes first.")
    source = snapshot(service, row)
    first, last = selection.first or 1, selection.last or len(source["pages"])
    if not first <= last <= len(source["pages"]):
        raise HTTPException(422, "Use pages from this PDF in reading order.")
    requested = set(selection.concepts)
    chosen = []
    for concept in source["concepts"]:
        if requested and concept["id"] not in requested:
            continue
        evidence = [e for e in concept["evidence"] if first <= e["page"] <= last]
        if not evidence:
            continue
        # A multi-page summary may mention material outside a narrow selection.
        summary = (
            concept["summary"]
            if len(evidence) == len(concept["evidence"])
            else evidence[0]["quote"]
        )
        chosen.append(
            dict(id=concept["id"], title=concept["title"], summary=summary, evidence=evidence[:3])
        )
    if not chosen or (requested and len(chosen) != len(selection.concepts)):
        raise HTTPException(422, "Choose concepts supported by the selected pages.")
    if not requested and len(chosen) > 28:
        # Represent the entire reading range even for a very large PDF.
        chosen = [chosen[round(i * (len(chosen) - 1) / 27)] for i in range(28)]
    return StudyMaterial(mode=selection.mode, concepts=chosen)


def install_documents(app, service, env, auth):
    @app.post("/v1/documents", status_code=201)
    async def upload(request: Request, owner: str = Depends(auth)):
        if request.headers.get("content-type", "").split(";")[0].lower() != "application/pdf":
            raise HTTPException(415, "Choose a PDF document.")
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_PDF:
                raise HTTPException(413, "Choose a smaller PDF or export a chapter.")
            data.extend(chunk)
        title = _title(request.headers.get("x-document-title", ""))
        return await run_in_threadpool(_save_notes, service, owner, title, bytes(data))

    @app.get("/v1/documents")
    def library(owner: str = Depends(auth)):
        return service.call("documents", owner=owner)

    @app.get("/v1/documents/{document}")
    def notes(document: str, owner: str = Depends(auth)):
        row = service.call("document", owner=owner, id=document)
        data = snapshot(service, row)
        return {
            "id": document,
            "title": row["title"],
            "status": row["status"],
            "pages": data["pages"],
            **({"concepts": data["concepts"]} if "concepts" in data else {}),
        }

    @app.post("/v1/documents/{document}/analyze", status_code=202)
    def analyze(document: str, options: AnalysisRequest, owner: str = Depends(auth)):
        if env.get("CHALK_ENABLE_PAID") != "1":
            raise HTTPException(403, "Document analysis is disabled.")
        if options.language != "indic" and options.language not in {
            f"{code}-IN" for code in SOURCE_LANGUAGES
        }:
            raise HTTPException(422, "Select the language of the document.")
        return service.call("analyzeDocument", owner=owner, id=document, language=options.language)

    @app.get("/v1/documents/{document}/status")
    def progress(document: str, owner: str = Depends(auth)):
        row = service.call("document", owner=owner, id=document)
        return {"status": row["status"]}

    @app.get("/v1/documents/{document}/file")
    def original(document: str, owner: str = Depends(auth)):
        row = service.call("document", owner=owner, id=document)
        return Response(
            b"".join(service.chunks(row["pdf"])),
            media_type="application/pdf",
            headers={
                "Content-Disposition": 'attachment; filename="notes.pdf"',
                "Content-Security-Policy": "default-src 'none'; sandbox",
            },
        )

    @app.delete("/v1/documents/{document}")
    def delete(document: str, owner: str = Depends(auth)):
        return service.call("deleteDocument", owner=owner, id=document)
