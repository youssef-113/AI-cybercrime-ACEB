import re
import unicodedata
from functools import lru_cache
from typing import Optional

try:
    import arabic_reshaper
    ARABIC_RESHAPER_AVAILABLE = True
except ImportError:
    ARABIC_RESHAPER_AVAILABLE = False

try:
    from bidi.algorithm import get_display
    BIDI_AVAILABLE = True
except ImportError:
    BIDI_AVAILABLE = False


ALEF_VARIANTS = {
    'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ٱ': 'ا',
}

TA_MARBUTA_VARIANTS = {'ة': 'ه'}

ALEF_MAQSURA_VARIANTS = {'ى': 'ي'}

OCR_CONFUSION_MAP = {
    'ﻭ': 'و', 'ﻱ': 'ي', 'ﻻ': 'لا', 'ﻼ': 'لا',
}

ARABIC_TO_ENGLISH_NUMS = {
    '٠': '0', '١': '1', '٢': '2', '٣': '3', '٤': '4',
    '٥': '5', '٦': '6', '٧': '7', '٨': '8', '٩': '9',
}

ENGLISH_TO_ARABIC_NUMS = {v: k for k, v in ARABIC_TO_ENGLISH_NUMS.items()}

_DIACRITICS_RE = re.compile(r'[\u064B-\u065F\u0670]')
_TATWEEL_RE = re.compile(r'\u0640')
_MULTISPACE_RE = re.compile(r'\s+')
_PUNCT_SPACE_RE = re.compile(r'\s+([،؛:!؟.,;:!?])')
_ARABIC_CHARS_RE = re.compile(r'[\u0600-\u06FF]+')
_ISOLATED_CHAR_RE = re.compile(r'\s[^a-zA-Z0-9\u0600-\u06FF\u0621-\u064A]\s')
_SEARCH_CLEAN_RE = re.compile(r'[^\u0600-\u06FFa-z0-9\s]')
_DIALECT_MAP = {
    'ده': 'هذا', 'دي': 'هذه', 'دول': 'هؤلاء',
    'كده': 'كذلك', 'بس': 'فقط', 'مش': 'ليس',
    'عايز': 'يريد', 'عاوز': 'يريد', 'هو': 'هو',
    'هي': 'هي', 'احنا': 'نحن', 'انتم': 'أنتم',
    'هما': 'هم', 'انا': 'أنا', 'انت': 'أنت',
    'انتي': 'أنت', 'دلوقتي': 'الآن', 'قبل كده': 'سابقا',
    'عشان': 'لأن', 'علشان': 'لأن', 'بعدين': 'ثم',
    'مين': 'من', 'ايه': 'ماذا', 'ماله': 'ما له',
    'معهوش': 'ليس معه', 'معاه': 'معه',
}


@lru_cache(maxsize=1024)
def normalize_arabic_text(text: str, normalize_dialect: bool = False) -> str:
    if not text:
        return ""

    text = remove_diacritics(text)
    text = remove_tatweel(text)

    for variant, standard in ALEF_VARIANTS.items():
        text = text.replace(variant, standard)
    for variant, standard in TA_MARBUTA_VARIANTS.items():
        text = text.replace(variant, standard)
    for variant, standard in ALEF_MAQSURA_VARIANTS.items():
        text = text.replace(variant, standard)
    for wrong, correct in OCR_CONFUSION_MAP.items():
        text = text.replace(wrong, correct)

    text = clean_ocr_noise(text)
    text = normalize_numbers_to_english(text)
    text = fix_spacing(text)

    if normalize_dialect:
        text = normalize_egyptian_dialect(text)

    return text


def normalize_egyptian_dialect(text: str) -> str:
    for colloquial, standard in _DIALECT_MAP.items():
        text = re.sub(r'\b' + re.escape(colloquial) + r'\b', standard, text)
    return text


def remove_diacritics(text: str) -> str:
    return _DIACRITICS_RE.sub('', text)


def remove_tatweel(text: str) -> str:
    return _TATWEEL_RE.sub('', text)


def fix_spacing(text: str) -> str:
    text = _MULTISPACE_RE.sub(' ', text)
    text = _PUNCT_SPACE_RE.sub(r'\1', text)
    return text.strip()


def normalize_numbers_to_english(text: str) -> str:
    for ar_num, en_num in ARABIC_TO_ENGLISH_NUMS.items():
        text = text.replace(ar_num, en_num)
    return text


def normalize_numbers_to_arabic(text: str) -> str:
    for en_num, ar_num in ENGLISH_TO_ARABIC_NUMS.items():
        text = text.replace(en_num, ar_num)
    return text


def clean_ocr_noise(text: str) -> str:
    text = ''.join(
        c for c in text
        if unicodedata.category(c)[0] != 'C' or c in '\n\t'
    )
    text = _ISOLATED_CHAR_RE.sub(' ', text)
    return text


def standardize_phone_format(text: str) -> str:
    text = re.sub(
        r'(?:\+20|0020)(10|11|12|15)(\d{8})',
        r'+20\1\2', text,
    )
    text = re.sub(
        r'(?<!\d)0(10|11|12|15)(\d{8})(?!\d)',
        r'+20\1\2', text,
    )
    text = re.sub(
        r'(?<!\d)0(10|11|12|15)[\s\-]?(\d{4})[\s\-]?(\d{4})(?!\d)',
        r'+20\1\2\3', text,
    )
    return text


def reshape_arabic_text(text: str) -> str:
    if not text or not ARABIC_RESHAPER_AVAILABLE:
        return text
    try:
        return arabic_reshaper.reshape(text)
    except Exception:
        return text


def prepare_for_display(text: str) -> str:
    if not text:
        return ""
    if ARABIC_RESHAPER_AVAILABLE:
        text = reshape_arabic_text(text)
    if BIDI_AVAILABLE:
        try:
            text = get_display(text)
        except Exception:
            pass
    return text


@lru_cache(maxsize=128)
def detect_language(text: str) -> str:
    if not text:
        return "en"

    arabic_chars = sum(1 for c in text if '\u0600' <= c <= '\u06FF')
    latin_chars = sum(1 for c in text if c.isascii() and c.isalpha())
    total_chars = arabic_chars + latin_chars

    if total_chars == 0:
        return "en"

    arabic_ratio = arabic_chars / total_chars
    latin_ratio = latin_chars / total_chars

    if arabic_ratio > 0.7:
        return "ar"
    elif latin_ratio > 0.7:
        return "en"
    else:
        return "mixed"


def extract_arabic_words(text: str) -> list:
    return _ARABIC_CHARS_RE.findall(text)


def normalize_for_search(text: str) -> str:
    text = normalize_arabic_text(text)
    text = text.lower()
    text = _SEARCH_CLEAN_RE.sub('', text)
    return text.strip()


def clear_caches() -> None:
    normalize_arabic_text.cache_clear()
    detect_language.cache_clear()
