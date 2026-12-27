"""Select excerpts for one private tutor question. Never send a whole book to a model."""

import asyncio
import json
import math
import re
import unicodedata
from collections import Counter

import httpx

from .concepts import _CHARS, _PAGES, _excerpts

_MODEL = "embeddinggemma-2"
_URL = "https://api.sarvam.ai/v2/embeddings"
_CANDIDATES = 24
# The page marker can precede or follow the number. Python's \d and int both
# recognize the decimal digits used in all six Studio languages.
_PAGE = (
    r"(?:pages?|pp?\.|pg\.?|पेज|पृष्ठ(?:ों)?|पन्ने|पन्ना|पान(?:े)?|"
    r"পৃষ্ঠা|পাতা|பக்கங்கள்|பக்கம்|பக்கத்தில்|పేజీలు|పేజీ|పేజి|పుటలు|పుట)"
)
_RANGE = r"(\d{1,6})(?!\d)(?:\s*(?:[-–—]|to|through|से|ते|থেকে|முதல்|నుండి)\s*(\d{1,6})(?!\d))?"
_REFERENCE = re.compile(
    rf"(?<!\w){_PAGE}\s*(?:no\.?|number|क्रमांक|संख्या|নম্বর|எண்|నంబర్|[:#])?\s*{_RANGE}"
    rf"|(?<!\w){_RANGE}\s*(?:st|nd|rd|th|वीं|वें|वा|व्या|ম|নম্বর|ஆம்|வது|వ)?\s*{_PAGE}",
    re.I,
)
# Keep combining vowel signs attached to their roots, unlike a plain \w+.
_WORD = re.compile(r"[\w\u0900-\u0963\u0980-\u09ff\u0b80-\u0bff\u0c00-\u0c7f]+")
_IGNORE = frozenset(
    "what how why explain me is this that the an of in and are on for does my please "
    "है क्या कैसे मुझे में से समझाओ का की या कसे आहे मला "
    "কি কী কেন এই আমাকে எப்படி என்ன இந்த ஏன் ఎలా ఇది ఏమిటి ఎందుకు".split()
)


class SemanticUnavailable(ValueError):
    """Let the tutor disclose the fallback and continue with local citations."""

    def __init__(self, matches):
        super().__init__("Semantic search unavailable. Using local page matches.")
        self.matches = matches


def _terms(text):
    words = _WORD.findall(unicodedata.normalize("NFKC", text).casefold())
    return {word for word in words if len(word) > 1 and word not in _IGNORE}


def _references(question):
    result = []
    for match in _REFERENCE.finditer(question):
        prefix, last, suffix, end = match.groups()
        start = int(prefix or suffix)
        stop = int(last or end or start)
        result.append((min(start, stop), max(start, stop)))
        if prefix:
            rest = question[match.end() :]
            # Also accept lists, without treating "pages 1 and 9" as a range.
            while more := re.match(
                r"\s*(?:,|and|&|और|आणि|ও|এবং|மற்றும்|మరియు)\s*(\d{1,6})(?!\d)", rest, re.I
            ):
                number = int(more[1])
                result.append((number, number))
                rest = rest[more.end() :]
    return result


def _shortlist(pages, question, current):
    references = _references(question)
    if references:
        # Never substitute a different page if the requested page is missing.
        pages = [p for p in pages if any(lo <= p["number"] <= hi for lo, hi in references)]
    spans = list(_excerpts(pages))
    if not spans:
        return [], []
    terms = _terms(_REFERENCE.sub(" ", question))
    overlap = [_terms(span["quote"]) & terms for span in spans]
    counts = Counter(term for hits in overlap for term in hits)
    weights = {t: math.log1p(len(spans) / count) for t, count in counts.items()}
    maximum = sum(weights.values()) or 1

    def rank(i):
        lexical = sum(weights[t] for t in overlap[i]) / maximum
        return lexical + (0.12 if spans[i]["page"] in current else 0)

    scores = [rank(i) for i in range(len(spans))]
    ranked = sorted(range(len(spans)), key=scores.__getitem__, reverse=True)
    # Reserve a spot for each explicitly named or current page, then lexical
    # matches. Sample across the rest so a paraphrase can find a distant section.
    chosen = {}
    for i in ranked:
        page = spans[i]["page"]
        if references or page in current:
            chosen.setdefault(page, i)
            if len(chosen) == _CANDIDATES:
                break
    indexes = list(chosen.values())
    for i in ranked:
        if len(indexes) >= _CANDIDATES * 2 // 3 or not scores[i]:
            break
        if i not in indexes:
            indexes.append(i)
    selected = set(indexes)
    remainder = [i for i in range(len(spans)) if i not in selected]
    slots = min(_CANDIDATES - len(indexes), len(remainder))
    for j in range(slots):
        indexes.append(remainder[round(j * (len(remainder) - 1) / max(1, slots - 1))])
    return [spans[i] for i in indexes], [scores[i] for i in indexes]


async def _similarity(client, key, question, candidates):
    inputs = [f"task: search result | query: {question}"]
    inputs.extend(f"title: none | text: {item['quote']}" for item in candidates)
    async with (
        asyncio.timeout(6),
        client.stream(
            "POST",
            _URL,
            headers={"api-subscription-key": key, "accept-encoding": "identity"},
            json={"model": _MODEL, "input": inputs, "encoding_format": "float"},
            follow_redirects=False,
        ) as response,
    ):
        response.raise_for_status()
        raw = bytearray()
        async for chunk in response.aiter_bytes(65536):
            if len(raw) + len(chunk) > 1024 * 1024:
                raise ValueError
            raw.extend(chunk)
    result = json.loads(raw)
    if result["model"] != _MODEL or len(result["data"]) != len(inputs):
        raise ValueError
    vectors = []
    for i, item in enumerate(sorted(result["data"], key=lambda row: row["index"])):
        vector = item["embedding"]
        if item["index"] != i or len(vector) != 768:
            raise ValueError
        if not math.isclose(math.sumprod(vector, vector), 1, abs_tol=0.01):
            raise ValueError
        vectors.append(vector)
    return [math.sumprod(vectors[0], doc) for doc in vectors[1:]]


def prepare_search(pages, question, current):
    """Shortlist locally to keep complete documents off the tutoring transport."""
    large = len(pages) > _PAGES or sum(len(p["text"]) for p in pages) > _CHARS
    candidates, lexical = (
        _shortlist(pages, question[:600], set(current)) if question.strip() else ([], [])
    )
    return {"candidates": candidates, "lexical": lexical, "large": large and bool(candidates)}


async def retrieve(search: dict, question: str, client: httpx.AsyncClient, key: str) -> list[dict]:
    """Send only candidates for semantic ranking. Return original excerpts."""
    question = question[:600]
    candidates, lexical, large = search["candidates"], search["lexical"], search["large"]
    explicit = _references(question)

    def best(scores):
        order = sorted(range(len(candidates)), key=scores.__getitem__, reverse=True)
        ordered = {}
        for i in order:
            if explicit or scores[i] > 0:
                item = candidates[i]
                ordered.setdefault(item["page"], item)
        if explicit:
            # Preserve page order for ranges even when the later page scores higher.
            return [ordered[p] for p in sorted(ordered)[:4]]
        return list(ordered.values())[:4]

    if not large or not candidates:
        return best(lexical)
    try:
        if not key:
            raise ValueError
        semantic = await _similarity(client, key, question, candidates)
    except (
        httpx.HTTPError,
        TimeoutError,
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
        RecursionError,
    ):
        raise SemanticUnavailable(best(lexical)) from None
    return best([s + 0.25 * local for s, local in zip(semantic, lexical, strict=True)])
