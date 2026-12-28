"""Studio's supported speech, script and Bulbul v4 Flash voice combinations."""

from dataclasses import dataclass
from typing import Literal

type Language = Literal[
    "en-IN",
    "hi-IN",
    "bn-IN",
    "mr-IN",
    "ta-IN",
    "te-IN",
    "gu-IN",
    "kn-IN",
    "ml-IN",
    "pa-IN",
    "od-IN",
]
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
    "gu-IN": LanguageProfile(
        "Gujarati",
        "ગુજરાતી",
        "Gujarati",
        {
            "pooja_gu_conversational": "Pooja · Conversational",
            "bhavik_gu_conversation": "Bhavik · Conversational",
        },
    ),
    "kn-IN": LanguageProfile(
        "Kannada",
        "ಕನ್ನಡ",
        "Kannada",
        {
            "hamsa_kn_narration": "Hamsa · Narration",
            "prajwal_kn_narration": "Prajwal · Narration",
        },
        words_per_minute=102,
    ),
    "ml-IN": LanguageProfile(
        "Malayalam",
        "മലയാളം",
        "Malayalam",
        {
            "anagha_ml_companion": "Anagha · Companion",
            "midhun_ml_companion": "Midhun · Companion",
        },
        words_per_minute=114,
    ),
    "pa-IN": LanguageProfile(
        "Punjabi",
        "ਪੰਜਾਬੀ",
        "Gurmukhi",
        {
            "harpreet_pa_narration": "Harpreet · Narration",
            "anand_pa_conversation": "Anand · Conversational",
        },
    ),
    "od-IN": LanguageProfile(
        "Odia",
        "ଓଡ଼ିଆ",
        "Oriya",  # Unicode letter names for the Odia script begin with ORIYA.
        {
            "jyotirmayee_or_edtech": "Jyotirmayee · Tutor",
            "debasish_or_narration": "Debasish · Narration",
        },
    ),
}
DEFAULT_VOICE = LANGUAGES[DEFAULT_LANGUAGE].default_voice
