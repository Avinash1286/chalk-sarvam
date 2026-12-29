"""Owner-selected study outlines. Keep page text and file references out of agent turns."""

import math

from fastapi import Depends, HTTPException

from ..documents import snapshot
from ..semantic_notes import _references, _terms

# The analysis schema bounds each summary at 520 characters. Keep complete summaries
# with their qualifications, even when a chapter has many more concepts than fit.
_CONCEPTS = 8
_LESSONS = 4


def _outline(source, question):
    ranges, query = _references(question)
    candidates = {}
    for item in source["concepts"]:
        pages = sorted({e["page"] for e in item["evidence"]})
        if not pages or pages[0] < 1 or pages[-1] > len(source["pages"]):
            continue
        # A summary backed by two pages may contain facts from either. Do not
        # attribute the whole claim to one page when the learner narrows scope.
        if ranges and not all(any(a <= n <= b for a, b in ranges) for n in pages):
            continue
        candidates[item["id"]] = {
            "id": item["id"],
            "title": item["title"],
            "summary": item["summary"],
            "pages": pages,
            "prerequisites": item.get("prerequisites", []),
        }

    terms = _terms(query)

    def score(key):
        row = candidates[key]
        return 2 * len(_terms(row["title"]) & terms) + len(_terms(row["summary"]) & terms)

    hits = sorted((key for key in candidates if score(key)), key=score, reverse=True)
    if hits:
        # Take the best match, then its foundation, before the next distinct idea.
        queue = hits
        chosen = set()
        while queue and len(chosen) < _CONCEPTS:
            key = queue.pop(0)
            if key not in chosen and key in candidates:
                chosen.add(key)
                queue[:0] = candidates[key]["prerequisites"]
    else:
        # Keep the full reading range represented in broad study-plan requests.
        keys = list(candidates)
        chosen = set(keys)
        if len(keys) > _CONCEPTS:
            chosen = {keys[round(i * (len(keys) - 1) / (_CONCEPTS - 1))] for i in range(_CONCEPTS)}

    result = []
    for key, row in candidates.items():
        if key in chosen:
            row["prerequisites"] = [k for k in row["prerequisites"] if k in chosen]
            result.append(row)
    return result


def _saved_lessons(service, owner, document_id, concepts):
    """Only reuse actual scene sources on the same PDF, in the lesson's page range."""
    result = []
    for lesson in service.call("library", owner=owner, cursor=None)["items"]:
        study = (lesson.get("details") or {}).get("study")
        if lesson["status"] != "complete" or not study or study["document"] != document_id:
            continue
        first, last = study.get("first", 1), study.get("last", math.inf)
        eligible = {c["id"] for c in concepts if any(first <= p <= last for p in c["pages"])}
        start = 0
        for cut, ids in zip(lesson["sceneEnds"], lesson.get("sourceIds", []), strict=False):
            covered = [key for key in ids if key in eligible]
            if covered:
                result.append(
                    {
                        "title": (lesson.get("title") or "Saved lesson")[:160],
                        "atMs": start,
                        "concepts": covered,
                    }
                )
                break
            start = math.ceil(cut * 25 - 1e-8) * 40
        if len(result) >= _LESSONS:
            break
    return result


def get_notes(service, owner, document_id, question=""):
    """Resolve a fresh, explicit attachment for a single turn or a local outline preview."""
    row = service.call("document", owner=owner, id=document_id)
    if row["status"] != "ready" or not row.get("analysis"):
        raise HTTPException(409, "Choose notes with a finished analysis.")
    source = snapshot(service, row)
    concepts = _outline(source, question)
    return {
        "pages": len(source["pages"]),
        "totalConcepts": len(source["concepts"]),
        "concepts": concepts,
        "lessons": _saved_lessons(service, owner, document_id, concepts) if concepts else [],
    }


def install_notes(app, service, auth, check):
    @app.get("/v1/coach/notes/{document}")
    def preview(document: str, owner: str = Depends(auth)):
        check()
        return get_notes(service, owner, document)
