from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

try:
    from arabic_utils import normalize_arabic_text
    from models import ExtractedEntity, EntityCollection
except ImportError:
    ExtractedEntity = None
    EntityCollection = None

PHONE_PATTERNS: List[Tuple[str, str, float]] = [
    (r'(\+20|0020)(10|11|12|15)\d{8}', 'international', 1.0),
    (r'0(10|11|12|15)\d{8}', 'local', 0.95),
    (r'0(10|11|12|15)[\s\-]?\d{4}[\s\-]?\d{4}', 'formatted', 0.9),
    (r'[٠-٩]{11,13}', 'arabic_numerals', 0.8),
]

AMOUNT_PATTERNS: List[Tuple[str, str, float]] = [
    (r'(\d+(?:,\d{3})*(?:\.\d{2})?)\s*(?:EGP|L\.E|LE|ج\.م|جنيه|جنية|الف|K|k)', 'egp', 1.0),
    (r'[٠-٩]{1,}(?:\.[٠-٩]{2})?\s*(?:جنيه|جنية)', 'arabic_nums', 0.9),
    (r'(\d{1,3}(?:,\d{3})*)\s*(?:إلى|ل|to|-)\s*(\d{1,3}(?:,\d{3})*)\s*(?:جنيه|EGP)', 'range', 0.85),
    (r'\$\s*\d+(?:,\d{3})*(?:\.\d{2})?', 'usd', 0.95),
    (r'\d+(?:,\d{3})*(?:\.\d{2})?\s*(?:€|EUR|يورو)', 'eur', 0.95),
    (r'(?:\$|USD)\s*\d[\d,.]*', 'usd_prefix', 0.9),
]

DATE_PATTERNS: List[Tuple[str, str, float]] = [
    (r'\d{1,2}[/-]\d{1,2}[/-]\d{2,4}', 'standard', 1.0),
    (r'[٠-٩]{1,2}[/-][٠-٩]{1,2}[/-][٠-٩]{2,4}', 'arabic_numerals', 0.9),
    (r'\d{1,2}\s+(?:يناير|فبراير|مارس|أبريل|مايو|يونيو|يوليو|أغسطس|سبتمبر|أكتوبر|نوفمبر|ديسمبر|January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{4}', 'written', 1.0),
    (r'(?:الاثنين|الثلاثاء|الأربعاء|الخميس|الجمعة|السبت|الأحد)\s+\d{1,2}\s+\w+\s+\d{4}', 'arabic_weekday', 0.85),
]

ACCOUNT_PATTERNS: List[Tuple[str, str, float]] = [
    (r'@[\w_\.]+', 'mention', 0.9),
    (r'(?:facebook\.com|fb\.com)/([\w\.]+)', 'facebook', 1.0),
    (r'instagram\.com/([\w\.]+)', 'instagram', 1.0),
    (r'(?:twitter\.com|x\.com)/([\w\.]+)', 'twitter', 1.0),
    (r'tiktok\.com/@([\w\.]+)', 'tiktok', 1.0),
    (r'wa\.me/(\+?\d+)', 'whatsapp', 1.0),
    (r'snapchat\.com/([\w\.]+)', 'snapchat', 0.95),
    (r'telegram\.me/([\w\.]+)', 'telegram', 0.95),
    (r'discord(?:app)?\.com/(?:invite/)?([\w]+)', 'discord', 0.9),
    (r'youtube\.com/@?([\w\.]+)', 'youtube', 0.95),
]

EMAIL_PATTERN = re.compile(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}', re.IGNORECASE)
URL_PATTERN = re.compile(r'https?://\S+|www\.\S+', re.IGNORECASE)
IBAN_PATTERN = re.compile(r'EG\d{27}')
BANK_ACCOUNT_PATTERN = re.compile(r'\b\d{8,20}\b')
NATIONAL_ID_PATTERN = re.compile(r'\b[0-9]{14}\b')
CASE_NUMBER_PATTERN = re.compile(r'(?:case|قضية|رقم|no|#)\s*:?\s*(\d{4,20})', re.IGNORECASE)
ADDRESS_PATTERN = re.compile(
    r'(?:شارع|ش|street|st|طريق|ميدان|عمارة|مبنى|building|رقم|منطقة|area|مدينة|city)\s+[\w\s]{3,50}',
    re.IGNORECASE
)
PERSON_PATTERN = re.compile(
    r'(?:السيد|السيدة|الاستاذ|المهندس|الدكتور|Mr|Mrs|Ms|Dr|Prof)\.?\s+([\u0600-\u06FF\w]{3,})',
    re.IGNORECASE
)


def extract_entities(text: str, block_id: Optional[str] = None) -> dict:
    entities: Dict[str, List[str]] = {
        "persons": [],
        "phones": [],
        "emails": [],
        "urls": [],
        "social_accounts": [],
        "bank_accounts": [],
        "iban": [],
        "amounts": [],
        "dates": [],
        "ids": [],
        "case_numbers": [],
        "addresses": [],
        "nationalities": [],
    }

    all_matches: List[Dict[str, Any]] = []

    for pattern, subtype, confidence in PHONE_PATTERNS:
        for match in re.finditer(pattern, text):
            val = re.sub(r'[\s\-]', '', match.group())
            all_matches.append({
                "value": val, "type": "phones", "confidence": confidence,
                "start": match.start(), "end": match.end(),
            })

    for pattern, subtype, confidence in AMOUNT_PATTERNS:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            val = match.group()
            all_matches.append({
                "value": val, "type": "amounts", "confidence": confidence,
                "start": match.start(), "end": match.end(),
            })

    for pattern, subtype, confidence in DATE_PATTERNS:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            val = match.group()
            all_matches.append({
                "value": val, "type": "dates", "confidence": confidence,
                "start": match.start(), "end": match.end(),
            })

    for pattern, subtype, confidence in ACCOUNT_PATTERNS:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            val = match.group()
            all_matches.append({
                "value": val, "type": "social_accounts", "confidence": confidence,
                "start": match.start(), "end": match.end(),
            })

    for match in EMAIL_PATTERN.finditer(text):
        val = match.group()
        all_matches.append({
            "value": val, "type": "emails", "confidence": 1.0,
            "start": match.start(), "end": match.end(),
        })

    for match in URL_PATTERN.finditer(text):
        val = match.group()
        all_matches.append({
            "value": val, "type": "urls", "confidence": 1.0,
            "start": match.start(), "end": match.end(),
        })

    for match in IBAN_PATTERN.finditer(text):
        val = match.group()
        all_matches.append({
            "value": val, "type": "iban", "confidence": 1.0,
            "start": match.start(), "end": match.end(),
        })

    for match in BANK_ACCOUNT_PATTERN.finditer(text):
        val = match.group()
        long_numeric = len(val) >= 10
        all_matches.append({
            "value": val, "type": "bank_accounts", "confidence": 0.95 if long_numeric else 0.6,
            "start": match.start(), "end": match.end(),
        })

    for match in NATIONAL_ID_PATTERN.finditer(text):
        val = match.group()
        all_matches.append({
            "value": val, "type": "ids", "confidence": 1.0,
            "start": match.start(), "end": match.end(),
        })

    for match in CASE_NUMBER_PATTERN.finditer(text):
        val = match.group(1)
        all_matches.append({
            "value": val, "type": "case_numbers", "confidence": 0.85,
            "start": match.start(), "end": match.end(),
        })

    for match in ADDRESS_PATTERN.finditer(text):
        val = match.group().strip()
        if len(val) >= 5:
            all_matches.append({
                "value": val, "type": "addresses", "confidence": 0.7,
                "start": match.start(), "end": match.end(),
            })

    for match in PERSON_PATTERN.finditer(text):
        val = match.group(1).strip()
        if len(val) >= 3:
            all_matches.append({
                "value": val, "type": "persons", "confidence": 0.8,
                "start": match.start(), "end": match.end(),
            })

    for match in re.finditer(r'[\u0600-\u06FF]{4,}', text):
        val = match.group().strip()
        if val and len(val) >= 4 and len(val) <= 30:
            all_matches.append({
                "value": val, "type": "nationalities", "confidence": 0.3,
                "start": match.start(), "end": match.end(),
            })

    all_matches.sort(key=lambda m: m["start"])

    for m in all_matches:
        key = m["type"]
        val = m["value"]
        conf = m["confidence"]
        if val not in entities[key]:
            entities[key].append(val)

    return entities


def extract_entities_with_confidence(text: str) -> Tuple[Dict[str, List[str]], List[ExtractedEntity]]:
    entities = extract_entities(text)
    detailed: List[ExtractedEntity] = []

    for pattern, subtype, confidence in PHONE_PATTERNS:
        for match in re.finditer(pattern, text):
            val = re.sub(r'[\s\-]', '', match.group())
            detailed.append(ExtractedEntity(
                text=val, label=f"phone/{subtype}", start=match.start(), end=match.end(), confidence=confidence,
            ))

    for pattern, subtype, confidence in AMOUNT_PATTERNS:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            detailed.append(ExtractedEntity(
                text=match.group(), label=f"amount/{subtype}", start=match.start(), end=match.end(), confidence=confidence,
            ))

    for pattern, subtype, confidence in DATE_PATTERNS:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            detailed.append(ExtractedEntity(
                text=match.group(), label=f"date/{subtype}", start=match.start(), end=match.end(), confidence=confidence,
            ))

    for match in EMAIL_PATTERN.finditer(text):
        detailed.append(ExtractedEntity(
            text=match.group(), label="email", start=match.start(), end=match.end(), confidence=1.0,
        ))

    for match in URL_PATTERN.finditer(text):
        detailed.append(ExtractedEntity(
            text=match.group(), label="url", start=match.start(), end=match.end(), confidence=1.0,
        ))

    for match in IBAN_PATTERN.finditer(text):
        detailed.append(ExtractedEntity(
            text=match.group(), label="iban", start=match.start(), end=match.end(), confidence=1.0,
        ))

    return entities, detailed


def disambiguate_overlaps(matches: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not matches:
        return []

    matches.sort(key=lambda m: (m["start"], -m["end"]))
    merged: List[Dict[str, Any]] = []

    for m in matches:
        if not merged:
            merged.append(m)
            continue
        last = merged[-1]
        if m["start"] < last["end"]:
            tiebreaker = ["phones", "emails", "iban", "urls", "social_accounts"]
            if m["type"] in tiebreaker and last["type"] not in tiebreaker:
                merged[-1] = m
            elif last["type"] in tiebreaker:
                pass
            elif m["confidence"] > last["confidence"]:
                merged[-1] = m
        else:
            merged.append(m)

    return merged


def merge_entities(entity_list: List[dict]) -> dict:
    merged: Dict[str, List[str]] = {
        "persons": [],
        "phones": [],
        "emails": [],
        "urls": [],
        "social_accounts": [],
        "bank_accounts": [],
        "iban": [],
        "amounts": [],
        "dates": [],
        "ids": [],
        "case_numbers": [],
        "addresses": [],
        "nationalities": [],
    }
    seen = {k: set() for k in merged}
    for e in entity_list:
        for key in merged:
            for val in e.get(key, []):
                if val not in seen[key]:
                    merged[key].append(val)
                    seen[key].add(val)
    return merged


def check_threat_indicators(text: str) -> Dict[str, Any]:
    keywords = [
        'هنشر', 'هكسر', 'هاجمك', 'هفضحك', 'هبعت',
        'سابعت', 'هاخد', 'هسرق', 'هدمر', 'هقتل',
        'publish', 'share', 'expose', 'hack', 'attack', 'threat',
        'kill', 'destroy', 'leak', 'دمر', 'حذف', 'كشف',
        'اختراق', 'فيروس', 'هجوم',
    ]
    found = [kw for kw in keywords if kw in text.lower()]
    score = min(len(found) / 3, 1.0) if found else 0.0
    return {
        "found_keywords": found,
        "threat_score": score,
        "is_threatening": score > 0.3,
    }
