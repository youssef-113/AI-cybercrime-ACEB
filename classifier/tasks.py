"""Celery tasks for async classification processing"""
import asyncio
import json
import logging
import os
import re
from typing import Any, Dict

from celery import Task

from services.common.celery_app import celery_app

logger = logging.getLogger("classifier.tasks")

CLASSIFIER_TASK_TIMEOUT = int(os.getenv("CLASSIFIER_TASK_TIMEOUT", "300"))
CLASSIFIER_MAX_RETRIES = int(os.getenv("CLASSIFIER_MAX_RETRIES", "3"))


class ClassifierTask(Task):
    abstract = True

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        logger.error("Classifier task %s failed: %s", task_id, str(exc))
        super().on_failure(exc, task_id, args, kwargs, einfo)


@celery_app.task(
    bind=True,
    base=ClassifierTask,
    name="services.classifier.tasks.classify_async",
    max_retries=CLASSIFIER_MAX_RETRIES,
    default_retry_delay=60,
    soft_time_limit=CLASSIFIER_TASK_TIMEOUT,
    time_limit=CLASSIFIER_TASK_TIMEOUT + 30,
)
def classify_async(self, text: str, entities: Dict[str, Any]) -> Dict[str, Any]:
    try:
        from .prompts import CLASSIFICATION_PROMPT
        from .crime_definitions import CRIME_DEFINITIONS
        from .arabic_utils import normalize_arabic
        from .article_mapping import get_suggested_articles
        from .validators import build_validation_notes
        from services.common.llm_client import llm_request

        LLM_MODEL = os.getenv("LLM_MODEL", "")

        clean_text = normalize_arabic(text)

        prompt = CLASSIFICATION_PROMPT.format(
            text=clean_text[:4000],
            entities=str(entities),
            crime_definitions=CRIME_DEFINITIONS,
        )

        content = asyncio.run(llm_request(prompt, model=LLM_MODEL, max_tokens=1000))

        try:
            data = json.loads(content)
        except Exception:
            try:
                json_match = re.search(r"\{.*\}", content, re.DOTALL)
                if not json_match:
                    raise ValueError("No JSON found")
                data = json.loads(json_match.group())
            except Exception:
                data = {
                    "crime_type": "unknown",
                    "confidence": 0.0,
                    "key_indicators": [],
                    "claims": [],
                    "missing_evidence": ["Could not parse classifier response"],
                    "classifier_notes": content[:200],
                }

        classification = {
            "crime_type": data.get("crime_type", "unknown"),
            "confidence": data.get("confidence", 0.5),
            "key_indicators": data.get("key_indicators", []),
            "claims": data.get("claims", []),
            "missing_evidence": data.get("missing_evidence", []),
            "classifier_notes": data.get("classifier_notes", ""),
        }

        validation_notes = build_validation_notes(
            classification.get("crime_type", "unknown"),
            entities,
        )
        if validation_notes:
            classification["missing_evidence"].extend(validation_notes)

        classification["suggested_articles"] = get_suggested_articles(
            classification.get("crime_type", "unknown"),
            classification.get("confidence", 0.0),
        )

        return {
            "status": "success",
            "classification": classification,
        }

    except Exception as e:
        logger.error("Classification failed: %s", str(e))
        raise
