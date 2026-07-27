import re
from functools import lru_cache

_ALEF_RE = re.compile(r"[إأآا]")
_YEH_RE = re.compile(r"[يى]")
_DIACRITICS_RE = re.compile(r"[ًٌٍَُِّْ]")
_TATWEEL_RE = re.compile(r"ـ")
_MULTISPACE_RE = re.compile(r"\s+")


def normalize_arabic(text: str) -> str:
    if not text:
        return text
    text = _ALEF_RE.sub("ا", text)
    text = _YEH_RE.sub("ي", text)
    text = _DIACRITICS_RE.sub("", text)
    text = _TATWEEL_RE.sub("", text)
    text = _MULTISPACE_RE.sub(" ", text).strip()
    return text
