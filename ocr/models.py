from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


class ExtractedEntity(BaseModel):
    text: str = Field(default="", description="Extracted entity text")
    label: str = Field(default="", description="Entity type label (person, phone, email, etc.)")
    start: int = Field(default=0, description="Start character offset in source text")
    end: int = Field(default=0, description="End character offset in source text")
    confidence: float = Field(default=0.0, ge=0.0, le=1.0, description="Confidence score for this entity match (0-1)")


class EntityCollection(BaseModel):
    persons: List[str] = Field(default=[], description="List of person names found", examples=[["محمد أحمد", "علي حسن"]])
    phones: List[str] = Field(default=[], description="List of phone numbers (standardized)", examples=[["+201012345678", "+201155667788"]])
    emails: List[str] = Field(default=[], description="List of email addresses", examples=[["user@example.com"]])
    urls: List[str] = Field(default=[], description="List of URLs", examples=[["https://facebook.com/profile"]])
    social_accounts: List[str] = Field(default=[], description="Social media handles/URLs")
    bank_accounts: List[str] = Field(default=[], description="Bank account numbers")
    iban: List[str] = Field(default=[], description="IBAN numbers", examples=[["EG12345678901234567890123456"]])
    amounts: List[str] = Field(default=[], description="Monetary amounts", examples=[["5000 EGP", "١٠٠٠ جنيه"]])
    dates: List[str] = Field(default=[], description="Dates found", examples=[["15/03/2024", "١ يناير ٢٠٢٤"]])
    ids: List[str] = Field(default=[], description="National ID or document numbers")
    case_numbers: List[str] = Field(default=[], description="Case or reference numbers")
    addresses: List[str] = Field(default=[], description="Physical addresses")
    nationalities: List[str] = Field(default=[], description="Nationalities mentioned")

    @field_validator('phones', mode='before')
    @classmethod
    def validate_phones(cls, v):
        if isinstance(v, list):
            return [p for p in v if len(p) >= 7]
        return v

    @field_validator('amounts', mode='before')
    @classmethod
    def validate_amounts(cls, v):
        if isinstance(v, list):
            return [a for a in v if any(c.isdigit() for c in a)]
        return v

    @field_validator('emails', mode='before')
    @classmethod
    def validate_emails(cls, v):
        if isinstance(v, list):
            return [e for e in v if '@' in e and '.' in e.split('@')[-1]]
        return v


class TimelineEvent(BaseModel):
    date: str = Field(default="", description="Date of the event", examples=[["2024-03-15", "15 يناير 2024"]])
    event: str = Field(default="", description="Event description")
    confidence: float = Field(default=0.0, ge=0.0, le=1.0, description="Confidence for this event extraction")


class OCRResponse(BaseModel):
    document_language: str = Field(default="unknown", description="Detected language (ar/en/mixed/unknown)", examples=[["ar", "en", "mixed"]])
    crime_type: str = Field(default="", description="Classified crime type", examples=[["cybercrime", "fraud", "threat", "harassment"]])
    confidence: float = Field(default=0.0, ge=0.0, le=1.0, description="Overall confidence score")
    summary: str = Field(default="", description="AI-generated summary")
    entities: EntityCollection = Field(default_factory=EntityCollection, description="Extracted entities")
    timeline: List[TimelineEvent] = Field(default=[], description="Extracted timeline of events")
    raw_text: str = Field(default="", description="Raw OCR text before processing")
    clean_text: str = Field(default="", description="Cleaned and normalized text")

    @field_validator('document_language')
    @classmethod
    def validate_language(cls, v):
        allowed = {"ar", "en", "mixed", "unknown"}
        return v if v in allowed else "unknown"

    @field_validator('crime_type')
    @classmethod
    def validate_crime_type(cls, v):
        if isinstance(v, str):
            return v.strip()
        return v


class OCRResult(BaseModel):
    text: str = Field(description="Extracted text from OCR engine")
    confidence: float = Field(description="OCR confidence score", ge=0.0, le=1.0)
    engine: str = Field(default="surya", description="OCR engine used", examples=[["surya", "tesseract"]])
    blocks: List[Dict[str, Any]] = Field(default=[], description="Detected text blocks with positions")
    fallback_triggered: bool = Field(default=False, description="Whether fallback engine was used")

    @field_validator('text')
    @classmethod
    def text_not_empty(cls, v):
        if not v:
            raise ValueError("OCR result text cannot be empty")
        return v


class JobStatus(BaseModel):
    job_id: str = Field(description="Unique job identifier")
    status: str = Field(description="Job status", examples=[["PENDING", "PROCESSING", "SUCCESS", "FAILURE"]])
    message: Optional[str] = Field(default=None, description="Status message or error detail")
    progress: Optional[float] = Field(default=None, ge=0.0, le=1.0, description="Progress percentage (0-1)")


class JobResult(BaseModel):
    job_id: str = Field(description="Unique job identifier")
    status: str = Field(description="Job result status", examples=[["SUCCESS", "FAILURE", "REVOKED"]])
    result: Optional[Dict[str, Any]] = Field(default=None, description="Job result data")
    error: Optional[str] = Field(default=None, description="Error message if failed")


class BatchOCRResponse(BaseModel):
    results: List[OCRResponse] = Field(default=[], description="Successful OCR results")
    errors: List[str] = Field(default=[], description="Error messages for failed items")
    total_processed: int = Field(default=0, description="Number of successfully processed items")
    total_errors: int = Field(default=0, description="Number of failed items")
