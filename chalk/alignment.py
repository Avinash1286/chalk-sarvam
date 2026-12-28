"""Map Saaras word observations onto the exact text spoken by Bulbul."""

import math
import re
import unicodedata

SAMPLE_RATE = 24_000

_SMALL = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()
# A comma can separate coordinates. Only remove Western or Indian digit grouping.
_INTEGER = r"\d{1,6}|\d{1,3},\d{3}|\d,\d{2},\d{3}"
_CARDINAL = re.compile(rf"({_INTEGER})(?:\.(\d+))?(%?)[.,!?]?")
_ORDINAL = re.compile(rf"({_INTEGER})(st|nd|rd|th)")


def _number(n: int) -> str:
    if n < 20:
        return _SMALL[n]
    if n < 100:
        return _TENS[n // 10] + (_SMALL[n % 10] if n % 10 else "")
    base, name = (100, "hundred") if n < 1000 else (1000, "thousand")
    return _number(n // base) + name + (_number(n % base) if n % base else "")


def _ordinal(n: int) -> str:
    cardinal = _number(n)
    for ending, spoken in (
        ("one", "first"),
        ("two", "second"),
        ("three", "third"),
        ("five", "fifth"),
        ("eight", "eighth"),
        ("nine", "ninth"),
        ("twelve", "twelfth"),
        ("y", "ieth"),
    ):
        if cardinal.endswith(ending):
            return cardinal.removesuffix(ending) + spoken
    return cardinal + "th"


def _key(text: str, *, classic: bool = False, expand_ordinals: bool = True) -> str:
    """Comparable spelling only. Never rewrite the output text."""
    text = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    text = text.replace("can't", "cannot").replace("won't", "willnot").replace("n't", "not")
    for ending, spoken in (("'re", "are"), ("'ll", "will"), ("'ve", "have"), ("'m", "am")):
        text = text.replace(ending, spoken)
    if not classic:
        # Dandas, quotes and closing brackets must not hide a numeric token.
        text = text.lstrip("([{\"'“‘").rstrip(".,!?;:।॥)]}\"'”")
        if not text.isascii():
            # Saaras may use ASCII digits even inside a word such as ५वाँ.
            text = "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text)
        if expand_ordinals and (ordinal := _ORDINAL.fullmatch(text)):
            n = int(ordinal[1].replace(",", ""))
            suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
            if ordinal[2] == suffix:
                return _ordinal(n)
    number = _CARDINAL.fullmatch(text.replace(",", "") if classic else text)
    if number:
        integer, decimals, percent = number.groups()
        text = _number(int(integer.replace(",", "")))
        if decimals:
            text += "point" + "".join(_SMALL[int(d)] for d in decimals)
        if percent:
            text += "percent"
    elif not classic and any(c.isdecimal() for c in text):
        # Mixed quantities still need their signs, separators and units.
        # Removing punctuation would make 1.5kg and 15kg the same anchor.
        return text
    return "".join(c for c in text if c.isalnum() or unicodedata.category(c).startswith("M"))


def _near(a: str, b: str) -> bool:
    """Allow one transcription edit on longer words."""
    if min(len(a), len(b)) < 5 or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) == 1
    short, long = sorted((a, b), key=len)
    i = next((i for i, c in enumerate(short) if c != long[i]), len(short))
    return short[i:] == long[i + 1 :]


def _matches(
    script: list[str], heard: list[str], timed: list[bool], exact: set[str]
) -> list[tuple[int, int, int, int]]:
    """Weighted longest common subsequence with one-to-many word boundaries."""
    n, m = len(script), len(heard)
    scores = [[0] * (m + 1) for _ in range(n + 1)]
    steps: dict[tuple[int, int], tuple[int, int]] = {}
    for i in reversed(range(n)):
        for j in reversed(range(m)):
            best = max(scores[i + 1][j], scores[i][j + 1])
            a, b = script[i], heard[j]
            # At least one side consumes just one token, e.g. "DNA" vs "D N A".
            x, y = i + 1, j + 1
            if a.startswith(b):
                while y < m and len(b) < len(a):
                    b += heard[y]
                    y += 1
            elif b.startswith(a):
                while x < n and len(a) < len(b):
                    a += script[x]
                    x += 1
            if a == b:
                value = 2 * (x - i + y - j)
            elif script[i] not in exact and heard[j] not in exact and _near(script[i], heard[j]):
                x, y, value = i + 1, j + 1, 2
            else:
                scores[i][j] = best
                continue
            candidate = value + any(timed[j:y]) + scores[x][y]
            if candidate >= best:
                steps[i, j] = (x, y)
                best = candidate
            scores[i][j] = best

    pairs = []
    i = j = 0
    while i < n and j < m:
        if (i, j) in steps:
            x, y = steps[i, j]
            pairs.append((i, x, j, y))
            i, j = x, y
        elif scores[i + 1][j] > scores[i][j + 1]:
            i += 1
        else:
            j += 1
    return pairs


def _span(observation: dict, duration: int) -> tuple[int, int] | None:
    times = observation.get("start"), observation.get("end")
    if any(v is None for v in times):
        return None
    if any(type(v) is not int and (type(v) is not float or not math.isfinite(v)) for v in times):
        raise ValueError("Invalid word timestamp")
    start, end = (round(max(0, min(v, duration / SAMPLE_RATE)) * SAMPLE_RATE) for v in times)
    return (start, end) if start < end else None


def align(
    script: str,
    observations: list[dict],
    duration_samples: int,
    phrases: list[str],
    *,
    classic: bool = False,
) -> dict:
    """Return half-open sample intervals on the original 24 kHz narration clock."""
    if not isinstance(observations, list) or not isinstance(phrases, list):
        raise ValueError("Expected word observations and cue phrases")
    if not phrases or not all(isinstance(p, str) for p in phrases) or " ".join(phrases) != script:
        raise ValueError("Cue phrases must exactly cover the narration")
    # A single transcription edit can change a quantity (eight vs eighty).
    # Only accept exact normalized spellings for numbers and measured units.
    exact = set() if classic else set(_SMALL + _TENS)

    def key_for(text: str) -> str:
        key = _key(text, classic=classic)
        if not classic and any(c.isdigit() for c in text):
            exact.add(key)
        return key

    tokens, keys, beats = [], [], []
    for phrase in phrases:
        first = len(keys)
        for token in phrase.split():
            if key := key_for(token):
                tokens.append(token)
                keys.append(key)
        if first == len(keys):
            raise ValueError("Each cue requires spoken words")
        beats.append((phrase, first, len(keys)))
    n = len(tokens)
    if type(duration_samples) is not int or duration_samples < n:
        raise ValueError("Invalid narration duration")

    heard, times = [], []
    for obs in observations:
        if not isinstance(obs, dict) or not isinstance(obs.get("text"), str):
            raise ValueError("Invalid word observation")
        if key := key_for(obs["text"]):
            heard.append(key)
            times.append(_span(obs, duration_samples))

    anchors, recognized = [], 0
    for i, x, j, y in _matches(keys, heard, [t is not None for t in times], exact):
        recognized += y - j
        spans = [t for t in times[j:y] if t is not None]
        if spans and (not anchors or spans[0][0] > anchors[-1][2]):
            anchors.append((i, x, spans[0][0], max(stop for _, stop in spans)))
    covered = sum(x - i for i, x, _, _ in anchors)
    # Require evidence in both directions. A common short phrase in an unrelated
    # recording should never be enough to time a scene.
    if covered * 2 < n or recognized * 2 < len(heard):
        raise ValueError("Insufficient matching word times for this narration")

    words = []

    def fill(first: int, stop: int, start: int, end: int, source: str) -> None:
        # Reserve a sample per word, then distribute remaining time by spelling length.
        weights = [len(k) for k in keys[first:stop]]
        free = end - start - len(weights)
        total = sum(weights)
        elapsed, left = 0, start
        for k, weight in enumerate(weights, 1):
            elapsed += weight
            right = start + k + free * elapsed // total
            words.append(
                {
                    "text": tokens[first + k - 1],
                    "start_sample": left,
                    "end_sample": right,
                    "source": source,
                }
            )
            left = right

    previous, cursor = 0, 0
    for index, (i, x, start, end) in enumerate(anchors):
        # Keep real pauses between timed words. Clip overlaps at the next onset.
        next_i, _, next_start, _ = (
            anchors[index + 1] if index + 1 < len(anchors) else (n, n, duration_samples, 0)
        )
        # A missed word can be absorbed into an adjacent timestamp. If there is
        # no gap to interpolate, divide the local span between the spoken words.
        if i and not index and start < i:
            start = min(end, next_start) * i // x
        start = min(max(start, cursor + i - previous), duration_samples - n + i)
        if next_i > x and next_start - end < next_i - x:
            end = start + (next_start - start) * (x - i) // (next_i - i)
        end = max(start + x - i, min(end, next_start, duration_samples - n + x))
        fill(previous, i, cursor, start, "interpolated")
        fill(i, x, start, end, "saaras" if x - i == 1 else "split")
        previous, cursor = x, end
    fill(previous, n, cursor, duration_samples, "interpolated")

    cues = [
        {
            "phrase": phrase,
            "start_sample": words[i]["start_sample"],
            "end_sample": words[x - 1]["end_sample"],
        }
        for phrase, i, x in beats
    ]
    return {"sample_rate": SAMPLE_RATE, "words": words, "cues": cues, "coverage": covered / n}


def label_onset(text: str, cue: dict, words: list[dict], *, classic: bool = False) -> dict:
    """Time a whole painted label at its spoken name within its own phrase."""

    def onset(word):
        return {"text": text, "start_sample": word["start_sample"], "source": word["source"]}

    local = [w for w in words if cue["start_sample"] <= w["start_sample"] < cue["end_sample"]]
    if not classic:
        # Preserve word boundaries and ordinal notation when possible. In
        # "one second ... 2nd mark", 2nd belongs to the mark. An initialism
        # such as DNA can still be named first as D N A.
        names = [[_key(t, expand_ordinals=False) for t in text.split()]]
        if text.isalpha() and text.isupper():
            names.append(list(text.casefold()))
        spellings = [_key(w["text"], expand_ordinals=False) for w in local]
        for i, first in enumerate(local):
            if any(parts and spellings[i : i + len(parts)] == parts for parts in names):
                return onset(first)
    target = "".join(_key(t, classic=classic) for t in text.split())
    for i, first in enumerate(local):
        phrase = ""
        for word in local[i:]:
            phrase += _key(word["text"], classic=classic)
            if not target.startswith(phrase):
                break
            if phrase == target:
                return onset(first)
    # A short formula or unspoken caption still belongs to its designated drawing.
    return {"text": text, "start_sample": cue["start_sample"], "source": "phrase"}
