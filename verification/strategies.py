from abc import ABC, abstractmethod
import re
import time
from typing import Dict, List, Optional, Type


_ARABIC_NORMALIZE = str.maketrans({
    "أ": "ا", "إ": "ا", "آ": "ا",
    "ة": "ه",
    "ى": "ي",
})


def _normalize_arabic(text: str) -> str:
    return text.translate(_ARABIC_NORMALIZE)


class AttackerStrategy(ABC):
    """Abstract base class for all crime-type attacker strategies."""

    name: str = "base"
    performance: Dict[str, float] = {"total_time": 0.0, "call_count": 0}

    @abstractmethod
    def generate_challenges(
        self,
        claims: List[dict],
        evidence_blocks: List[dict],
    ) -> List[str]:
        pass

    def execute(self, claims: List[dict], evidence_blocks: List[dict]) -> List[str]:
        t0 = time.perf_counter()
        result = self.generate_challenges(claims, evidence_blocks)
        elapsed = time.perf_counter() - t0
        self.performance["total_time"] += elapsed
        self.performance["call_count"] += 1
        return result

    def _text_of(self, blocks: List[dict]) -> str:
        raw = " ".join(b.get("normalized_text", "") for b in blocks).lower()
        return _normalize_arabic(raw)

    def _keyword_match(self, text: str, keywords: tuple) -> bool:
        norm_text = _normalize_arabic(text.lower())
        norm_keywords = [_normalize_arabic(kw.lower()) for kw in keywords]
        return any(kw in norm_text for kw in norm_keywords)

    def _claim_amounts(self, claims: List[dict]) -> List[float]:
        amounts = []
        for c in claims:
            raw = c.get("amount") or c.get("value")
            if raw is not None:
                try:
                    amounts.append(float(str(raw).replace(",", "")))
                except ValueError:
                    pass
        return amounts

    def _evidence_amounts(self, evidence_blocks: List[dict]) -> List[float]:
        amounts = []
        for b in evidence_blocks:
            for entity in b.get("entities", {}).get("amounts", []):
                try:
                    amounts.append(float(str(entity["value"]).replace(",", "")))
                except (ValueError, KeyError):
                    pass
        return amounts


class FinancialFraudAttacker(AttackerStrategy):
    name = "financial_fraud"

    RECEIPT_KEYWORDS = (
        "receipt", "transaction", "transfer", "wire", "ايصال", "إيصال",
        "تحويل", "حواله", "حوالة", "عمليه", "عملية",
    )
    FRAUD_KEYWORDS = (
        "fraud", "احتيال", "غش", "blacklisted", "suspended",
        "frozen", "محظور", "مجمد",
    )

    def generate_challenges(self, claims: List[dict], evidence_blocks: List[dict]) -> List[str]:
        challenges: List[str] = []
        text = self._text_of(evidence_blocks)

        if not self._has_transaction_receipt(text):
            challenges.append(
                "No bank transfer receipt or transaction proof found. "
                "Provide an official receipt with transaction ID, date, and amount."
            )

        if not self._has_verified_fraudulent_account(text):
            challenges.append(
                "The suspect account has not been verified as fraudulent. "
                "Attach bank confirmation or an official complaint acknowledgment."
            )

        if not self._amounts_consistent(claims, evidence_blocks):
            challenges.append(
                "Claimed monetary amounts are inconsistent with documented evidence. "
                "Reconcile all figures before submission."
            )

        if not self._has_identity_of_suspect(evidence_blocks):
            challenges.append(
                "Suspect identity (name, national ID, or account number) is missing from evidence."
            )

        return challenges

    def _has_transaction_receipt(self, text: str) -> bool:
        return self._keyword_match(text, self.RECEIPT_KEYWORDS)

    def _has_verified_fraudulent_account(self, text: str) -> bool:
        return self._keyword_match(text, self.FRAUD_KEYWORDS)

    def _amounts_consistent(self, claims: List[dict], evidence_blocks: List[dict]) -> bool:
        claim_amounts = self._claim_amounts(claims)
        evidence_amounts = self._evidence_amounts(evidence_blocks)
        if not claim_amounts or not evidence_amounts:
            return False
        for ca in claim_amounts:
            if not any(abs(ea - ca) / max(ca, 1) <= 0.05 for ea in evidence_amounts):
                return False
        return True

    def _has_identity_of_suspect(self, evidence_blocks: List[dict]) -> bool:
        for b in evidence_blocks:
            entities = b.get("entities", {})
            if entities.get("persons") or entities.get("account_numbers"):
                return True
        return False


class BlackmailAttacker(AttackerStrategy):
    name = "blackmail"

    THREAT_KEYWORDS = (
        "will expose", "will publish", "سأنشر", "سانشر", "سأكشف", "ساكشف",
        "unless", "إلا إذا", "الا اذا", "demand", "أطالب", "اطالب", "pay or",
        "ادفع وإلا", "ادفع والا",
    )
    CONTENT_KEYWORDS = (
        "photo", "video", "صورة", "صوره", "فيديو", "recording",
        "تسجيل", "screenshot", "لقطة شاشة", "لقطه شاشه", "document", "وثيقة", "وثيقه",
    )
    DEMAND_KEYWORDS = (
        "pay", "transfer", "ادفع", "حول", "send money",
        "أرسل", "ارسل", "جنيه", "egp", "dollar", "$", "\u20ac",
    )

    def generate_challenges(self, claims: List[dict], evidence_blocks: List[dict]) -> List[str]:
        challenges: List[str] = []
        text = self._text_of(evidence_blocks)

        if not self._has_explicit_threat(text):
            challenges.append(
                "No explicit threat language detected in evidence. "
                "Provide screenshots or recordings containing the actual threat."
            )

        if not self._has_content_reference(text):
            challenges.append(
                "No evidence that compromising content actually exists. "
                "Document proof that the blackmailer possesses the alleged material."
            )

        if not self._has_clear_demand(text):
            challenges.append(
                "The demand is not clearly stated in evidence. "
                "Include communication showing a specific monetary or other demand."
            )

        if not self._has_communication_chain(evidence_blocks):
            challenges.append(
                "No communication chain (messages, emails, call logs) was provided "
                "to establish an ongoing blackmail pattern."
            )

        return challenges

    def _has_explicit_threat(self, text: str) -> bool:
        return self._keyword_match(text, self.THREAT_KEYWORDS)

    def _has_content_reference(self, text: str) -> bool:
        return self._keyword_match(text, self.CONTENT_KEYWORDS)

    def _has_clear_demand(self, text: str) -> bool:
        return self._keyword_match(text, self.DEMAND_KEYWORDS)

    def _has_communication_chain(self, evidence_blocks: List[dict]) -> bool:
        comm_types = {"whatsapp", "sms", "email", "chat", "message", "رسالة", "واتساب"}
        for b in evidence_blocks:
            if b.get("doc_type", "").lower() in comm_types:
                return True
            if any(ct in b.get("normalized_text", "").lower() for ct in comm_types):
                return True
        return False


class SextortionAttacker(AttackerStrategy):
    name = "sextortion"

    def generate_challenges(self, claims: List[dict], evidence_blocks: List[dict]) -> List[str]:
        challenges: List[str] = []
        text = self._text_of(evidence_blocks)

        if not self._keyword_match(text, ("صريح", "فاضح", "عارية", "nude", "explicit", "intimate")):
            challenges.append(
                "No evidence of explicit or intimate content being threatened for exposure."
            )

        if not self._keyword_match(text, self.BlackmailAttacker.THREAT_KEYWORDS):
            challenges.append(
                "No explicit threat of exposure detected in evidence."
            )

        return challenges


class ForgeryAttacker(AttackerStrategy):
    name = "forgery"

    def generate_challenges(self, claims: List[dict], evidence_blocks: List[dict]) -> List[str]:
        challenges: List[str] = []
        text = self._text_of(evidence_blocks)

        if not self._has_original_document(evidence_blocks):
            challenges.append(
                "Original (unaltered) document not provided for comparison."
            )

        if not self._has_expert_opinion(text):
            challenges.append(
                "No forensic or expert opinion on document authenticity included."
            )

        if not self._has_issuing_authority_confirmation(text):
            challenges.append(
                "No confirmation from the issuing authority that the document is forged."
            )

        return challenges

    def _has_original_document(self, evidence_blocks: List[dict]) -> bool:
        return any(b.get("is_original", False) for b in evidence_blocks)

    def _has_expert_opinion(self, text: str) -> bool:
        keywords = ("expert", "forensic", "خبير", "فحص", "تقرير خبره", "تقرير خبرة")
        return self._keyword_match(text, keywords)

    def _has_issuing_authority_confirmation(self, text: str) -> bool:
        keywords = ("authority", "ministry", "وزاره", "وزارة", "جهه اصدار", "جهة إصدار", "official denial")
        return self._keyword_match(text, keywords)


class HarassmentAttacker(AttackerStrategy):
    name = "harassment"

    def generate_challenges(self, claims: List[dict], evidence_blocks: List[dict]) -> List[str]:
        challenges: List[str] = []
        text = self._text_of(evidence_blocks)

        if not self._has_repeated_incidents(evidence_blocks):
            challenges.append(
                "Only a single incident documented; harassment typically requires a pattern. "
                "Provide evidence of repeated incidents."
            )

        if not self._has_witness_or_report(text):
            challenges.append(
                "No witness statement or prior police report included."
            )

        if not self._has_perpetrator_identity(evidence_blocks):
            challenges.append(
                "Perpetrator's identity not established in evidence."
            )

        return challenges

    def _has_repeated_incidents(self, evidence_blocks: List[dict]) -> bool:
        dated = [b for b in evidence_blocks if b.get("date")]
        unique_dates = {b["date"] for b in dated}
        return len(unique_dates) >= 2

    def _has_witness_or_report(self, text: str) -> bool:
        keywords = ("witness", "شاهد", "police report", "بلاغ", "محضر")
        return self._keyword_match(text, keywords)

    def _has_perpetrator_identity(self, evidence_blocks: List[dict]) -> bool:
        for b in evidence_blocks:
            if b.get("entities", {}).get("persons"):
                return True
        return False


class PrivacyViolationAttacker(AttackerStrategy):
    name = "privacy_violation"

    def generate_challenges(self, claims: List[dict], evidence_blocks: List[dict]) -> List[str]:
        challenges: List[str] = []
        text = self._text_of(evidence_blocks)

        if not self._keyword_match(text, ("share", "publish", "نشر", "تسريب", "فضح", "كشف", "leak", "expose")):
            challenges.append(
                "No evidence of unauthorized sharing or publication of private information."
            )

        if not self._keyword_match(text, ("personal", "بيانات", "معلومات", "خاص", "خصوصي", "عنوان", "رقم")):
            challenges.append(
                "No personal data (address, phone, ID number) identified in the shared content."
            )

        return challenges


class GenericAttacker(AttackerStrategy):
    name = "generic"

    def generate_challenges(self, claims: List[dict], evidence_blocks: List[dict]) -> List[str]:
        challenges: List[str] = []
        text = self._text_of(evidence_blocks)

        if not claims:
            challenges.append("No structured claims provided.")

        if not evidence_blocks:
            challenges.append("No evidence blocks submitted.")
        elif len(evidence_blocks) < 2:
            challenges.append(
                "Only one evidence block found; corroborating evidence is recommended."
            )

        claim_amounts = self._claim_amounts(claims)
        evidence_amounts = self._evidence_amounts(evidence_blocks)
        if claim_amounts and not evidence_amounts:
            challenges.append(
                "Monetary amounts are mentioned in claims but not found in any evidence block."
            )

        return challenges


STRATEGY_MAP: Dict[str, AttackerStrategy] = {
    "financial_fraud": FinancialFraudAttacker(),
    "blackmail": BlackmailAttacker(),
    "extortion": BlackmailAttacker(),
    "sextortion": SextortionAttacker(),
    "forgery": ForgeryAttacker(),
    "harassment": HarassmentAttacker(),
    "stalking": HarassmentAttacker(),
    "privacy_violation": PrivacyViolationAttacker(),
}

FALLBACK_CHAIN: List[Type[AttackerStrategy]] = [
    FinancialFraudAttacker,
    BlackmailAttacker,
    HarassmentAttacker,
    GenericAttacker,
]


def get_strategy(crime_type: str) -> AttackerStrategy:
    return STRATEGY_MAP.get(crime_type.lower().strip(), GenericAttacker())


def get_strategy_performance() -> Dict[str, Dict[str, float]]:
    return {
        name: strategy.performance
        for name, strategy in STRATEGY_MAP.items()
    } | {"generic": GenericAttacker().performance}
