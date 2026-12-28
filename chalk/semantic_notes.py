"""Select excerpts for one private tutor question. Never send a whole book to a model."""

import asyncio
import math
import re
import unicodedata
from collections import Counter

import httpx

from .concepts import _CHARS, _PAGES, _excerpts
from .sarvam import _object

_MODEL = "embeddinggemma-2"
_URL = "https://api.sarvam.ai/v2/embeddings"
_CANDIDATES = 24
_RESULTS = 4
# The page marker can precede or follow the number. Python's \d and int both
# recognize the decimal digits used in all six Studio languages.
_PAGE = (
    r"(?:pages?|pp?\.|pg\.?|पेज|पृष्ठ(?:ों)?|पन्ने|पन्ना|पान(?:े)?|"
    r"পৃষ্ঠা|পাতা|பக்கங்கள்|பக்கம்|பக்கத்தில்|పేజీలు|పేజీ|పేజి|పుటలు|పుట)"
)
_RANGE = r"(\d{1,6})(?!\d)(?:\s*(?:[-–—]|to|through|से|ते|থেকে|முதல்|నుండి)\s*(\d{1,6})(?!\d))?"
_REFERENCE = re.compile(
    rf"(?<!\w){_PAGE}\s*(?:no\.?|number|क्रमांक|संख्या|নম্বর|எண்|నంబర్)?\s*[:#]?\s*{_RANGE}"
    rf"|(?<!\w){_RANGE}\s*(?:st|nd|rd|th|वीं|वें|वा|व्या|ম|নম্বর|ஆம்|வது|వ)?\s*{_PAGE}(?![a-z])",
    re.I,
)
_AND = r"(?:and|&|और|आणि|ও|এবং|மற்றும்|మరియు)"
_MORE = re.compile(rf"\s*(?:,\s*{_AND}?|{_AND})\s*{_RANGE}(?!\.\d|\s*[%°])", re.I)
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
    """Separate page selectors from search terms, including mixed lists and ranges."""
    ranges, parts = [], []
    end = 0
    for match in _REFERENCE.finditer(question):
        if match.start() < end:
            continue
        parts.append(question[end : match.start()])
        prefix, last, suffix, stop = match.groups()
        ranges.append((prefix or suffix, last or stop))
        end = match.end()
        if prefix:
            while more := _MORE.match(question, end):
                ranges.append(more.groups())
                end = more.end()
    parts.append(question[end:])
    return [sorted((int(a), int(b or a))) for a, b in ranges], " ".join(parts)


def _shortlist(pages, question, current):
    references, query = _references(question)
    if references:
        # Never substitute a different page if the requested page is missing.
        pages = [p for p in pages if any(lo <= p["number"] <= hi for lo, hi in references)]
    spans = list(_excerpts(pages))
    if not spans:
        return [], []
    terms = _terms(query)
    overlap = [_terms(span["quote"]) & terms for span in spans]
    counts = Counter(term for hits in overlap for term in hits)
    weights = {t: math.log1p(len(spans) / count) for t, count in counts.items()}
    maximum = sum(weights.values()) or 1

    def rank(i):
        lexical = sum(weights[t] for t in overlap[i]) / maximum
        return lexical + (0.12 if not references and spans[i]["page"] in current else 0)

    scores = [rank(i) for i in range(len(spans))]
    ranked = sorted(range(len(spans)), key=scores.__getitem__, reverse=True)
    # Reserve a spot for each explicitly named or current page, then lexical
    # matches. Sample across the rest so a paraphrase can find a distant section.
    chosen = {}
    for i in ranked:
        page = spans[i]["page"]
        if references or page in current:
            chosen.setdefault(page, i)
    indexes = list(chosen.values())
    available = range(len(spans))
    if len(indexes) > _CANDIDATES:
        # A range can span hundreds of pages. Keep the first result set,
        # then sample the remaining pages instead of stopping at page 24.
        ranked = indexes
        available = sorted(ranked)
        indexes = ranked[:_RESULTS]
    for i in ranked:
        if len(indexes) >= _CANDIDATES * 2 // 3 or not scores[i]:
            break
        if i not in indexes:
            indexes.append(i)
    selected = set(indexes)
    remainder = [i for i in available if i not in selected]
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
    result = _object(raw.decode("utf-8"))
    if result["model"] != _MODEL or len(result["data"]) != len(inputs):
        raise ValueError
    vectors = []
    for i, item in enumerate(sorted(result["data"], key=lambda row: row["index"])):
        vector = item["embedding"]
        if type(item["index"]) is not int or item["index"] != i:
            raise ValueError
        if (
            not isinstance(vector, list)
            or len(vector) != 768
            or any(type(x) not in (int, float) for x in vector)
        ):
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
    explicit, query = _references(question)

    def best(scores):
        order = sorted(range(len(candidates)), key=scores.__getitem__, reverse=True)
        ordered = {}
        for i in order:
            if explicit or scores[i] > 0:
                item = candidates[i]
                ordered.setdefault(item["page"], item)
        if explicit:
            # Select the strongest matches before restoring PDF order. A broad
            # range without a topic still starts at the beginning of the range.
            pages = list(ordered) if _terms(query) else sorted(ordered)
            return [ordered[p] for p in sorted(pages[:_RESULTS])]
        return list(ordered.values())[:_RESULTS]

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
