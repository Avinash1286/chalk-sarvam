"""Map real scene boundaries to the original PDF through the private analysis."""

import math

from fastapi import HTTPException

from .documents import snapshot
from .study_practice import recall_practice


def locate(page, evidence):
    quote = evidence["quote"]
    # Give a precise box only for an unambiguous source block. PDF.js also
    # handles native text locally for digital pages.
    hits = [
        block["box"] for block in page.get("blocks", []) if quote in " ".join(block["text"].split())
    ]
    if not hits and page.get("blocks"):
        blocks = page["blocks"]
        strings = [" ".join(block["text"].split()) for block in blocks]
        text = " ".join(strings)
        if text.count(quote) == 1:
            start = text.index(quote)
            at = 0
            for content, block in zip(strings, blocks, strict=True):
                if at < start + len(quote) and start < at + len(content):
                    hits.append(block["box"])
                at += len(content) + 1
            if hits:
                left, top, right, bottom = zip(*hits, strict=True)
                hits = [[min(left), min(top), max(right), max(bottom)]]
    return {**evidence, **({"box": hits[0]} if len(hits) == 1 else {})}


def _linked(service, owner, job):
    lesson = service.call("status", owner=owner, id=job)
    study = (lesson.get("details") or {}).get("study")
    if not study or lesson["status"] == "cancelled":
        raise HTTPException(404, "No linked notes.")
    doc = service.call("document", owner=owner, id=study["document"])
    data = snapshot(service, doc)
    concepts = {c["id"]: c for c in data["concepts"]}
    first, last = study.get("first", 1), study.get("last", len(data["pages"]))
    scenes = []
    start = 0
    for i, (cut, ids) in enumerate(
        zip(lesson["sceneEnds"], lesson.get("sourceIds", []), strict=True), 1
    ):
        end = math.ceil(cut * 25 - 1e-8) * 40
        items = []
        for key in ids:
            concept = concepts[key]
            evidence = [
                locate(data["pages"][e["page"] - 1], e)
                for e in concept["evidence"]
                if first <= e["page"] <= last
            ][:3]
            items.append({"id": key, "title": concept["title"], "evidence": evidence})
        scenes.append({"number": i, "startMs": start, "endMs": end, "concepts": items})
        start = end
    return {"document": study["document"], "title": doc["title"], "scenes": scenes}, data


def sources(service, owner, job):
    return _linked(service, owner, job)[0]


def practice(service, owner, job):
    """Anchor each question to its first taught scene, within the selected pages."""
    linked, data = _linked(service, owner, job)
    generated = {q["id"]: q for q in data.get("practice", [])}
    originals = {c["id"]: c for c in data["concepts"]}
    timing = {}
    cards = []
    for scene in linked["scenes"]:
        for concept in scene["concepts"]:
            key = concept["id"]
            cited = concept["evidence"]
            if key in timing or not cited:
                continue
            timing[key] = {"scene": scene["number"], "startMs": scene["startMs"]}
            question = generated.get(key)
            if (
                question
                and len(cited) == len(originals[key]["evidence"])
                and any(e["page"] == question["page"] for e in cited)
            ):
                continue
            # A page subset or old notes. Use the actual in-range passage
            # for recall instead of a summary covering excluded pages.
            cards.append(
                {
                    "id": key,
                    "title": concept["title"],
                    "summary": cited[0]["quote"],
                    "evidence": [{"page": cited[0]["page"], "quote": cited[0]["quote"]}],
                }
            )
    generated.update((q["id"], q) for q in recall_practice(cards))
    return {"items": [{**generated[key], **stamp} for key, stamp in timing.items()]}
