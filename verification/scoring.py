"""Evidence Scoring - Calculate strength score 0-100"""
import os
from typing import Dict, Optional, Tuple


SCORING_WEIGHTS_ENV = os.getenv("VERIFICATION_SCORING_WEIGHTS", "")
SCORING_WEIGHTS = {
    "explicit_threat_found": 20,
    "financial_demand_found": 20,
    "contact_identified": 15,
    "multiple_evidence_files": 15,
    "ocr_confidence_high": 15,
    "law_articles_retrieved": 10,
    "date_timestamp_found": 5,
    "verification_passed": 15,
}
if SCORING_WEIGHTS_ENV:
    try:
        import json
        parsed = json.loads(SCORING_WEIGHTS_ENV)
        SCORING_WEIGHTS.update(parsed)
    except (json.JSONDecodeError, TypeError):
        pass

VERIFICATION_PASSED_BONUS = SCORING_WEIGHTS.get("verification_passed", 15)
CAP_APPROVED = int(os.getenv("VERIFICATION_CAP_APPROVED", "100"))
CAP_REVISION = int(os.getenv("VERIFICATION_CAP_REVISION", "65"))
CAP_UNVERIFIED = int(os.getenv("VERIFICATION_CAP_UNVERIFIED", "40"))

GRADE_STRONG = int(os.getenv("VERIFICATION_GRADE_STRONG", "75"))
GRADE_MEDIUM = int(os.getenv("VERIFICATION_GRADE_MEDIUM", "45"))


def calculate_score(
    verification: dict,
    entities: dict,
    article_count: int,
    evidence_blocks: Optional[list] = None,
) -> Tuple[int, dict]:
    if evidence_blocks is None:
        evidence_blocks = []

    crime_type = verification.get("crime_type", "").lower()

    breakdown: Dict[str, int] = {
        "explicit_threat_found": 0,
        "financial_demand_found": 0,
        "contact_identified": 0,
        "multiple_evidence_files": 0,
        "ocr_confidence_high": 0,
        "law_articles_retrieved": 0,
        "date_timestamp_found": 0,
        "verification_passed": 0,
    }

    threat_types = {"blackmail", "extortion", "sextortion", "harassment", "stalking"}
    if crime_type in threat_types:
        if entities.get("threats") or any(
            t in str(entities.get("threat_keywords", []))
            for t in ["blackmail", "threat", "scam"]
        ):
            breakdown["explicit_threat_found"] = SCORING_WEIGHTS["explicit_threat_found"]
    elif crime_type in {"financial_fraud", "phishing"}:
        if entities.get("threats") or entities.get("fraud_indicators"):
            breakdown["explicit_threat_found"] = SCORING_WEIGHTS["explicit_threat_found"]
    else:
        if entities.get("threats"):
            breakdown["explicit_threat_found"] = SCORING_WEIGHTS["explicit_threat_found"]

    financial_types = {"financial_fraud", "phishing", "blackmail", "extortion", "sextortion"}
    if crime_type in financial_types:
        if entities.get("amounts"):
            breakdown["financial_demand_found"] = SCORING_WEIGHTS["financial_demand_found"]
    else:
        if entities.get("amounts"):
            breakdown["financial_demand_found"] = SCORING_WEIGHTS.get("financial_demand_found", 20) // 2

    if entities.get("phones") or entities.get("accounts") or entities.get("urls"):
        breakdown["contact_identified"] = SCORING_WEIGHTS["contact_identified"]

    if evidence_blocks:
        file_count = len({b.get("file_name") for b in evidence_blocks if b.get("file_name")})
    else:
        file_count = entities.get("file_count", 1)
    if file_count >= 2:
        breakdown["multiple_evidence_files"] = SCORING_WEIGHTS["multiple_evidence_files"]
    elif file_count == 1:
        breakdown["multiple_evidence_files"] = SCORING_WEIGHTS["multiple_evidence_files"] // 3

    if evidence_blocks:
        confidences = [b.get("confidence", 0) for b in evidence_blocks]
        avg_conf = sum(confidences) / len(confidences) if confidences else 0
    else:
        avg_conf = entities.get("ocr_confidence", 0)
    if avg_conf > 0.75:
        breakdown["ocr_confidence_high"] = SCORING_WEIGHTS["ocr_confidence_high"]
    elif avg_conf > 0.5:
        breakdown["ocr_confidence_high"] = int(avg_conf * SCORING_WEIGHTS["ocr_confidence_high"])

    if article_count > 0:
        breakdown["law_articles_retrieved"] = min(article_count * 3, SCORING_WEIGHTS["law_articles_retrieved"])

    if entities.get("dates"):
        breakdown["date_timestamp_found"] = SCORING_WEIGHTS["date_timestamp_found"]

    if verification.get("final_status") == "APPROVED":
        breakdown["verification_passed"] = VERIFICATION_PASSED_BONUS
    elif verification.get("final_status") == "NEEDS_REVISION":
        breakdown["verification_passed"] = VERIFICATION_PASSED_BONUS - 5

    total = sum(breakdown.values())

    if verification.get("final_status") == "APPROVED":
        cap = CAP_APPROVED
    elif verification.get("final_status") == "NEEDS_REVISION":
        cap = CAP_REVISION
    else:
        cap = CAP_UNVERIFIED
    total = min(total, cap)

    if total >= GRADE_STRONG:
        grade = "STRONG"
    elif total >= GRADE_MEDIUM:
        grade = "MEDIUM"
    else:
        grade = "WEAK"

    breakdown["grade"] = grade

    return total, breakdown
