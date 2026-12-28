"""Read scientific notation aloud without changing the source shown to learners."""

import re
import unicodedata

from .languages import Language

# Fallbacks for literal symbols that survive drafting. A transliterated technical
# word fits into an existing sentence without guessing its grammatical case.
_MATH: dict[Language, tuple[str, str, str, str]] = {
    "en-IN": ("minus", "squared", "cubed", "to the power of"),
    "hi-IN": ("माइनस", "स्क्वेयर", "क्यूब", "की घात"),
    "bn-IN": ("মাইনাস", "স্কোয়ার", "কিউব", "পাওয়ার"),
    "mr-IN": ("मायनस", "स्क्वेअर", "क्यूब", "घातांक"),
    "ta-IN": ("மைனஸ்", "ஸ்கொயர்", "கியூப்", "பவர்"),
    "te-IN": ("మైనస్", "స్క్వేర్", "క్యూబ్", "పవర్"),
    "gu-IN": ("માઇનસ", "સ્ક્વેર", "ક્યુબ", "ઘાત"),
    "kn-IN": ("ಮೈನಸ್", "ಸ್ಕ್ವೇರ್", "ಕ್ಯೂಬ್", "ಪವರ್"),
    "ml-IN": ("മൈനസ്", "സ്ക്വയർ", "ക്യൂബ്", "പവർ"),
    "pa-IN": ("ਮਾਈਨਸ", "ਸਕਵੇਅਰ", "ਕਿਊਬ", "ਦੀ ਘਾਤ"),
    "od-IN": ("ମାଇନସ୍", "ସ୍କୋୟାର୍", "କ୍ୟୁବ୍", "ଘାତ"),
}
_POWER = re.compile(r"(?<=[A-Za-zα-ωΑ-Ω\d)])(?:[⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+|\^[−-]?\d+)(?![⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹])")
_UNITS = {
    "mm": "millimeter",
    "cm": "centimeter",
    "m": "meter",
    "km": "kilometer",
}


def spoken_notation(text: str, language: Language) -> str:
    """Expand only unambiguous patterns. Keep ranges, dates and ionic charges intact."""
    minus, square, cube, power = _MATH[language]

    def exponent(match: re.Match) -> str:
        digits = unicodedata.normalize("NFKC", match[0].lstrip("^"))
        if digits == "2":
            return " " + square
        if digits == "3":
            return " " + cube
        if digits.startswith(("−", "-")):
            digits = minus + " " + digits[1:]
        return f" {power} {digits}"

    def unit(match: re.Match) -> str:
        number, stem, suffix = match.groups()
        kind = "square" if suffix in ("²", "^2") else "cubic"
        plural = "" if number == "1" else "s"
        return f"{number} {kind} {_UNITS[stem]}{plural}"

    def volume(match: re.Match) -> str:
        number, prefix = match.groups()
        scale = "milli" if prefix == "m" else "micro"
        return f"{number} {scale}liter" + ("" if number == "1" else "s")

    if language == "en-IN":
        text = re.sub(r"(?<!\w)(\d+(?:\.\d+)?)\s*(mm|cm|km|m)(²|³|\^2|\^3)(?!\w|⁺|⁻)", unit, text)
        text = re.sub(r"(?<!\w)(\d+(?:\.\d+)?)\s*([mμµ])[lL](?!\w)", volume, text)
        text = re.sub(r"(?<=\d)\s*m/s(?:²|\^2)(?!\w)", " meters per second squared", text)
        text = re.sub(r"π(?=[a-zA-Z])", "pi ", text)
    text = _POWER.sub(exponent, text)
    # U+2212 is mathematical minus even without a space (e.g. 8−3).
    # An ASCII hyphen is ambiguous between numbers. Leave 5-12 alone.
    text = re.sub(r"(?<=\S)−(?=\s*(?:\d|\.\d|[a-zA-Z]))", " −", text)
    return re.sub(r"−\s*(?=\d|\.\d|[a-zA-Z])|(?<![\w.])-(?=\d|\.\d)", minus + " ", text)
