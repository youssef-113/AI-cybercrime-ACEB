from datetime import datetime
from typing import Dict, List, Optional, Tuple
import re
import os


_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def _normalize_arabic_numerals(text: str) -> str:
    return text.translate(_ARABIC_DIGITS)


_DATE_FORMATS_ENV = os.getenv("VERIFICATION_DATE_FORMATS", "")
_DATE_FORMATS = [
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%Y/%m/%d",
    "%d %B %Y",
    "%d %b %Y",
    "%B %d, %Y",
    "%b %d, %Y",
    "%d/%m/%y",
    "%m/%d/%Y",
    "%Y.%m.%d",
]
if _DATE_FORMATS_ENV:
    _DATE_FORMATS = [fmt.strip() for fmt in _DATE_FORMATS_ENV.split(",")]

_DATE_PATTERN = re.compile(
    r"(?:\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{2,4}"
    r"|\d{4}[\/\-]\d{1,2}[\/\-]\d{1,2}"
    r"|\d{1,2}\s+\w+\s+\d{4}"
    r"|[٠-٩]{1,2}[\/\-][٠-٩]{1,2}[\/\-][٠-٩]{2,4})",
    re.VERBOSE,
)


def parse_date_flexible(date_str: str) -> Optional[datetime]:
    normalized = _normalize_arabic_numerals(date_str.strip())
    normalized = normalized.replace(".", "/")

    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(normalized, fmt)
        except ValueError:
            continue

    return None


def extract_dates_from_text(text: str) -> List[Tuple[str, Optional[datetime]]]:
    raw_dates = _DATE_PATTERN.findall(text)
    results = []
    for raw in raw_dates:
        parsed = parse_date_flexible(raw)
        results.append((raw, parsed))
    return results


GAP_THRESHOLDS = {
    "low": 7,
    "medium": 30,
    "high": 90,
}


def _gap_severity(days: int) -> str:
    if days > GAP_THRESHOLDS["high"]:
        return "critical"
    if days > GAP_THRESHOLDS["medium"]:
        return "high"
    if days > GAP_THRESHOLDS["low"]:
        return "medium"
    return "low"


def _detect_gaps(events: List[dict]) -> List[dict]:
    dated = [(i, e) for i, e in enumerate(events) if e.get("date")]
    gaps: List[dict] = []

    for idx in range(len(dated) - 1):
        pos_a, event_a = dated[idx]
        pos_b, event_b = dated[idx + 1]

        delta_days = (event_b["date"] - event_a["date"]).days

        if delta_days > GAP_THRESHOLDS["low"]:
            gaps.append({
                "between_positions": [pos_a, pos_b],
                "between_block_ids": [event_a["block_id"], event_b["block_id"]],
                "from_date": event_a["date"].isoformat(),
                "to_date": event_b["date"].isoformat(),
                "gap_days": delta_days,
                "severity": _gap_severity(delta_days),
                "description": (
                    f"Gap of {delta_days} days between "
                    f"'{event_a['file_name']}' and '{event_b['file_name']}'"
                ),
            })

    return gaps


def _resolve_block_date(
    block: dict,
    entities: dict,
    evidence_text: str = "",
) -> Optional[datetime]:
    block_id = block.get("block_id")

    for date_entity in entities.get("dates", []):
        if date_entity.get("source_block") == block_id:
            parsed = parse_date_flexible(date_entity.get("value", ""))
            if parsed:
                return parsed

    inline_dates = extract_dates_from_text(block.get("normalized_text", ""))
    for _raw, parsed in inline_dates:
        if parsed:
            return parsed

    raw_field = block.get("date") or block.get("timestamp")
    if raw_field:
        return parse_date_flexible(str(raw_field))

    if evidence_text and block.get("normalized_text"):
        for date_entity in entities.get("dates", []):
            if date_entity.get("source_block"):
                continue
            date_val = date_entity.get("value", "")
            parsed = parse_date_flexible(date_val)
            if parsed and date_val in evidence_text:
                return parsed

    return None


def build_validated_timeline(
    evidence_text: str,
    entities: dict,
    evidence_blocks: List[dict],
) -> dict:
    events: List[dict] = []

    for block in evidence_blocks:
        resolved_date = _resolve_block_date(block, entities, evidence_text)
        events.append({
            "date": resolved_date,
            "date_raw": resolved_date.isoformat() if resolved_date else None,
            "block_id": block.get("block_id"),
            "file_name": block.get("file_name", "unknown"),
            "doc_type": block.get("doc_type", "unknown"),
            "event_summary": block.get("normalized_text", "")[:200],
            "has_date": resolved_date is not None,
            "confidence": block.get("confidence", 1.0),
        })

    dated_events = sorted([e for e in events if e["has_date"]], key=lambda x: x["date"])
    undated_events = [e for e in events if not e["has_date"]]
    sorted_events = dated_events + undated_events

    gaps = _detect_gaps(sorted_events)

    total = len(sorted_events)
    dated_count = len(dated_events)
    undated_count = len(undated_events)
    coverage = dated_count / total if total else 0.0

    return {
        "events": sorted_events,
        "gaps": gaps,
        "has_chronology": dated_count >= 2,
        "undated_count": undated_count,
        "total_events": total,
        "date_coverage": round(coverage, 3),
    }


def timeline_summary(timeline: dict) -> str:
    lines = [
        f"Timeline: {timeline['total_events']} events  |  "
        f"{timeline['total_events'] - timeline['undated_count']} dated  |  "
        f"{timeline['undated_count']} undated  |  "
        f"Coverage: {timeline['date_coverage'] * 100:.0f}%",
        f"Chronology established: {'Yes' if timeline['has_chronology'] else 'No'}",
    ]

    if timeline["gaps"]:
        lines.append(f"Gaps detected ({len(timeline['gaps'])}):")
        for g in timeline["gaps"]:
            lines.append(f"  [{g['severity'].upper()}] {g['gap_days']} days \u2014 {g['description']}")
    else:
        lines.append("No significant gaps detected.")

    return "\n".join(lines)
