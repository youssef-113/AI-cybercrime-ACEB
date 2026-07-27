"""Classifier Service - Stage 3a: Crime Classification"""
import asyncio
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter
from pydantic import BaseModel, Field

from .arabic_utils import normalize_arabic
from .article_mapping import get_suggested_articles
from .crime_definitions import CRIME_DEFINITIONS
from .metrics_runtime import get_runtime_metrics, record_classification, start_timer
from .models import ClassificationOutput
from .prompts import CLASSIFICATION_PROMPT
from .validators import build_validation_notes
from services.common.llm_client import llm_request

logger = logging.getLogger("classifier.main")

router = APIRouter(prefix="/classifier")

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "")
MAX_TEXT_LENGTH = int(os.getenv("CLASSIFIER_MAX_TEXT_LENGTH", "4000"))
LLM_TIMEOUT = int(os.getenv("CLASSIFIER_LLM_TIMEOUT", "60"))
LLM_MAX_RETRIES = int(os.getenv("CLASSIFIER_MAX_RETRIES", "2"))

CRIME_TYPES: List[str] = list(CRIME_DEFINITIONS.keys())


class ClassificationRequest(BaseModel):
    text: str = Field(description="Evidence text to classify")
    entities: Dict[str, Any] = Field(description="Extracted entities from OCR")
    user_id: Optional[str] = Field(default=None, description="User ID for metrics")
    session_id: Optional[str] = Field(default=None, description="Session ID for metrics")


@router.get("/health")
def health() -> Dict[str, str]:
    llm_ok = False
    redis_ok = False

    llm_provider = os.getenv("LLM_PROVIDER", "ollama")
    try:
        if llm_provider == "ollama":
            ollama_url = os.getenv("OLLAMA_BASE_URL", "http://ollama:11434")
            r = httpx.get(f"{ollama_url}/api/tags", timeout=2.0)
            llm_ok = r.status_code == 200
        elif llm_provider == "huggingface":
            llm_ok = bool(os.getenv("HF_TOKEN", ""))
        elif llm_provider == "groq":
            llm_ok = bool(os.getenv("GROQ_API_KEY", ""))
    except Exception:
        llm_ok = False

    try:
        from services.common.cache import cache
        redis_ok = cache.enabled
    except Exception:
        redis_ok = False

    status = "healthy" if llm_ok else "degraded"
    return {
        "status": status,
        "service": "classifier",
        "version": "1.1.0",
        "llm": "ok" if llm_ok else "unavailable",
        "redis": "ok" if redis_ok else "unavailable",
    }


@router.get("/metrics")
def metrics() -> Dict[str, Any]:
    return get_runtime_metrics()


@router.post("/classify", response_model=ClassificationOutput)
async def classify(request: ClassificationRequest) -> ClassificationOutput:
    start_time = start_timer()

    clean_text = normalize_arabic(request.text)

    prompt = CLASSIFICATION_PROMPT.format(
        text=clean_text[:MAX_TEXT_LENGTH],
        entities=str(request.entities),
        crime_definitions=CRIME_DEFINITIONS,
    )

    content = ""
    fallback_note = ""

    for attempt in range(LLM_MAX_RETRIES + 1):
        try:
            content = await asyncio.wait_for(
                llm_request(prompt, model=LLM_MODEL, max_tokens=1000),
                timeout=LLM_TIMEOUT,
            )
            break
        except asyncio.TimeoutError:
            fallback_note = f"LLM request timed out after {LLM_TIMEOUT}s (attempt {attempt + 1})"
            logger.warning(fallback_note)
            if attempt < LLM_MAX_RETRIES:
                await asyncio.sleep(2 ** attempt)
            else:
                content = ""
        except Exception as e:
            fallback_note = f"LLM call failed: {e} (attempt {attempt + 1})"
            logger.warning(fallback_note)
            if attempt < LLM_MAX_RETRIES:
                await asyncio.sleep(2 ** attempt)
            else:
                content = ""

    classification = parse_classification(content)

    if not content and fallback_note:
        classification["classifier_notes"] = fallback_note

    validation_notes = build_validation_notes(
        classification.get("crime_type", "unknown"),
        request.entities,
    )

    if validation_notes:
        classification["missing_evidence"].extend(validation_notes)

    classification["suggested_articles"] = get_suggested_articles(
        classification.get("crime_type", "unknown"),
        classification.get("confidence", 0.0),
    )

    latency = start_timer() - start_time

    record_classification(
        crime_type=classification.get("crime_type", "unknown"),
        latency_seconds=latency,
        success=bool(content),
    )

    return ClassificationOutput(**classification)


def parse_classification(content: str) -> Dict[str, Any]:
    if not content or not content.strip():
        return {
            "crime_type": "unknown",
            "confidence": 0.0,
            "key_indicators": [],
            "claims": [],
            "missing_evidence": ["No response from classifier model"],
            "classifier_notes": "Empty LLM response",
        }

    try:
        data = json.loads(content)
    except Exception:
        try:
            json_match = re.search(r"\{.*\}", content, re.DOTALL)
            if not json_match:
                raise ValueError("No JSON found in LLM response")

            data = json.loads(json_match.group())
        except Exception:
            return {
                "crime_type": "unknown",
                "confidence": 0.0,
                "key_indicators": [],
                "claims": [],
                "missing_evidence": ["Could not parse classifier response as JSON"],
                "classifier_notes": content[:300],
            }

    return {
        "crime_type": data.get("crime_type", "unknown"),
        "confidence": min(max(float(data.get("confidence", 0.5)), 0.0), 1.0),
        "key_indicators": data.get("key_indicators", []),
        "claims": data.get("claims", []),
        "missing_evidence": data.get("missing_evidence", []),
        "classifier_notes": data.get("classifier_notes", ""),
    }
