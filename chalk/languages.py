"""Studio's supported speech, script and Bulbul v4 Flash voice combinations."""

from dataclasses import dataclass
from typing import Literal

type Language = Literal["en-IN", "hi-IN", "bn-IN", "mr-IN", "ta-IN", "te-IN"]
DEFAULT_LANGUAGE: Language = "en-IN"


@dataclass(frozen=True, slots=True)
class LanguageProfile:
    name: str
    native_name: str
    script: str
    voices: dict[str, str]
    words_per_minute: int = 132

    @property
    def default_voice(self) -> str:
        return next(iter(self.voices))


LANGUAGES: dict[Language, LanguageProfile] = {
    "en-IN": LanguageProfile(
        "English",
        "English",
        "Latin",
        {
            "aparna_en_edtech": "Aparna · Tutor",
            "dev_en_conversational": "Dev · Conversational",
            "sanchita_en_companion": "Sanchita · Companion",
            "sunny_en_social": "Sunny · Social",
        },
    ),
    "hi-IN": LanguageProfile(
        "Hindi",
        "हिन्दी",
        "Devanagari",
        {
            "ishita_hi_edtech": "Ishita · Tutor",
            "shruti_hi_edtech": "Shruti · Tutor",
        },
    ),
    "bn-IN": LanguageProfile(
        "Bengali",
        "বাংলা",
        "Bengali",
        {
            "roopa_bn_conversational": "Roopa · Conversational",
            "arnab_bn_conversation": "Arnab · Conversational",
        },
    ),
    "mr-IN": LanguageProfile(
        "Marathi",
        "मराठी",
        "Devanagari",
        {
            "neha_mr_narration": "Neha · Narration",
            "soham_mr_narration": "Soham · Narration",
        },
    ),
    "ta-IN": LanguageProfile(
        "Tamil",
        "தமிழ்",
        "Tamil",
        {
            "gokul_ta_narration": "Gokul · Narration",
            "meenakshi_ta_narration": "Meenakshi · Narration",
        },
        words_per_minute=102,
    ),
    "te-IN": LanguageProfile(
        "Telugu",
        "తెలుగు",
        "Telugu",
        {
            "kavitha_te_narration": "Kavitha · Narration",
            "tarun_te_narration": "Tarun · Narration",
        },
        words_per_minute=96,
    ),
}
DEFAULT_VOICE = LANGUAGES[DEFAULT_LANGUAGE].default_voice
