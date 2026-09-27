from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import tempfile
import time
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from arabic_utils import clear_caches, detect_language, normalize_arabic_text
from chroma_store import health_check as chroma_health, store_ocr_result
from entities import check_threat_indicators, extract_entities, merge_entities
from models import BatchOCRResponse, JobResult, JobStatus, OCRResponse
from ocr_engine import get_ocr_engine, reset_ocr_engine
from reasoning import build_ocr_response, reason_text

logger = logging.getLogger("ocr.main")

MAX_FILE_SIZE = int(os.getenv("MAX_FILE_SIZE_BYTES", str(10 * 1024 * 1024)))
MAX_IMAGE_DIMENSION = int(os.getenv("MAX_IMAGE_DIMENSION", "8000"))
MAX_PDF_PAGES = int(os.getenv("MAX_PDF_PAGES", "20"))
OCR_TIMEOUT = int(os.getenv("OCR_TIMEOUT", "120"))
OCR_CACHE_ENABLED = os.getenv("OCR_CACHE_ENABLED", "true").lower() == "true"
MAX_BATCH_FILES = int(os.getenv("MAX_BATCH_FILES", "10"))
MAX_OCR_TEXT_LENGTH = int(os.getenv("MAX_OCR_TEXT_LENGTH", "50000"))

ALLOWED_MIME = {
    "image/png", "image/jpeg", "image/jpg",
    "image/webp", "image/tiff", "application/pdf",
    "text/plain",
}
MAGIC_BYTES: Dict[bytes, str] = {
    b"\x89PNG": "image/png",
    b"\xFF\xD8\xFF": "image/jpeg",
    b"%PDF": "application/pdf",
    b"RIFF": "image/webp",
    b"II*\x00": "image/tiff",
    b"MM\x00*": "image/tiff",
}

router = APIRouter(prefix="/ocr")


def _validate_magic_bytes(content: bytes) -> str:
    for magic, mime in MAGIC_BYTES.items():
        if content[:len(magic)] == magic:
            return mime
    raise HTTPException(
        status_code=415,
        detail="Unsupported file type \u2014 must be PNG, JPEG, WebP, TIFF, or PDF. "
               "If you uploaded an image, it may be corrupted or use an unsupported format.",
    )


def _validate_file(content: bytes, filename: str) -> str:
    if len(content) > MAX_FILE_SIZE:
        max_mb = MAX_FILE_SIZE // (1024 * 1024)
        actual_mb = len(content) // (1024 * 1024)
        raise HTTPException(
            status_code=413,
            detail=f"File too large ({actual_mb} MB). Maximum allowed is {max_mb} MB. "
                   f"Please compress or split the file.",
        )
    if len(content) == 0:
        raise HTTPException(
            status_code=400,
            detail="Empty file received. Please upload a non-empty image or document.",
        )
    if filename.lower().endswith(".txt"):
        return "text/plain"
    return _validate_magic_bytes(content)


async def _ocr_process(content: bytes, filename: str) -> OCRResponse:
    mime = _validate_file(content, filename)

    if filename.lower().endswith(".txt"):
        text = content.decode("utf-8", errors="ignore")
        clean = normalize_arabic_text(text)
        qwen_data = reason_text(clean) if clean.strip() else None
        response = build_ocr_response(text, clean, qwen_data)
        response.document_language = detect_language(text)
        await asyncio.to_thread(store_ocr_result, response, document_id=filename)
        return response

    engine = get_ocr_engine()
    start = time.perf_counter()

    try:
        ocr_result = await asyncio.wait_for(
            asyncio.to_thread(engine.extract_text, content, filename),
            timeout=OCR_TIMEOUT,
        )
    except asyncio.TimeoutError:
        logger.warning("OCR timed out after %ds for %s", OCR_TIMEOUT, filename)
        return OCRResponse(
            raw_text="", clean_text="",
            confidence=0.0, document_language="unknown",
            crime_type="", summary=f"OCR processing timed out after {OCR_TIMEOUT} seconds. "
                                   f"Try a smaller image or lower resolution.",
        )
    except Exception as exc:
        logger.warning("OCR failed for %s: %s", filename, exc)
        return OCRResponse(
            raw_text="", clean_text="",
            confidence=0.0, document_language="unknown",
            crime_type="", summary=f"OCR processing error: {exc}",
        )

    raw_text = ocr_result.text[:MAX_OCR_TEXT_LENGTH]
    clean_text = normalize_arabic_text(raw_text)
    lang = detect_language(clean_text)

    qwen_data = None
    if clean_text.strip():
        qwen_data = reason_text(clean_text)

    response = build_ocr_response(raw_text, clean_text, qwen_data)
    if response.document_language == "unknown" and lang:
        response.document_language = lang

    await asyncio.to_thread(store_ocr_result, response, document_id=filename)

    return response


@router.get("/health")
async def health() -> Dict[str, Any]:
    engine = get_ocr_engine()
    engine_metrics = engine.get_metrics()
    ch = await asyncio.to_thread(chroma_health)

    status = "healthy" if engine_metrics.get("initialized") else "degraded"

    return {
        "status": status,
        "service": "ocr",
        "version": "2.1.0",
        "engine": {
            "initialized": engine_metrics.get("initialized", False),
            "surya_available": engine_metrics.get("surya_available", False),
            "requests": engine_metrics.get("total_requests", 0),
            "errors": engine_metrics.get("errors", 0),
            "circuit_state": engine_metrics.get("circuit_state", "closed"),
            "warm": engine_metrics.get("warm", False),
        },
        "chroma": ch,
        "limits": {
            "max_file_size_mb": MAX_FILE_SIZE // (1024 * 1024),
            "ocr_timeout_s": OCR_TIMEOUT,
            "max_batch_files": MAX_BATCH_FILES,
        },
    }


@router.get("/engines/status")
async def engines_status() -> Dict[str, Any]:
    engine = get_ocr_engine()
    m = engine.get_metrics()
    return {
        "initialized": m.get("initialized", False),
        "surya": {
            "available": m.get("surya_available", False),
            "requests": m.get("total_requests", 0),
            "errors": m.get("errors", 0),
            "avg_confidence": m.get("avg_confidence", 0.0),
            "avg_latency_ms": m.get("avg_latency_ms", 0.0),
            "circuit_state": m.get("circuit_state", "closed"),
        },
        "qwen": {
            "available": True,
        },
        "chroma": await asyncio.to_thread(chroma_health),
    }


@router.get("/cache/clear")
async def clear_cache() -> Dict[str, str]:
    from arabic_utils import clear_caches as clear_arabic_caches
    from chroma_store import clear_query_cache

    clear_arabic_caches()
    clear_query_cache()
    return {"status": "ok", "message": "Caches cleared"}


@router.post("/extract", response_model=OCRResponse)
async def extract_text(file: UploadFile = File(...)) -> OCRResponse:
    content = await file.read()
    return await _ocr_process(content, file.filename or "upload")


@router.post("/extract/batch", response_model=BatchOCRResponse)
async def extract_batch(files: List[UploadFile] = File(...)) -> BatchOCRResponse:
    if len(files) > MAX_BATCH_FILES:
        raise HTTPException(
            status_code=400,
            detail=f"Too many files ({len(files)}). Maximum batch size is {MAX_BATCH_FILES}. "
                   f"Please split into smaller batches.",
        )

    tasks = [
        _ocr_process(await f.read(), f.filename or f"file_{i}")
        for i, f in enumerate(files)
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    ok_results: List[OCRResponse] = []
    errors: List[str] = []
    for r in results:
        if isinstance(r, OCRResponse):
            ok_results.append(r)
        else:
            errors.append(str(r))

    return BatchOCRResponse(
        results=ok_results,
        errors=errors,
        total_processed=len(ok_results),
        total_errors=len(errors),
    )


@router.post("/jobs/upload", response_model=JobStatus)
async def ocr_upload(file: UploadFile = File(...)) -> JobStatus:
    content = await file.read()
    filename = file.filename or "upload"
    _validate_file(content, filename)

    suffix = os.path.splitext(filename)[1] or ".bin"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    try:
        from tasks import process_image_async
        task = process_image_async.delay(tmp_path, filename)
        return JobStatus(job_id=task.id, status="PENDING", message="Job enqueued")
    except Exception as exc:
        os.unlink(tmp_path)
        logger.error("Failed to enqueue OCR job: %s", exc)
        raise HTTPException(
            status_code=503,
            detail=f"Could not enqueue job. The task queue may be unavailable. Error: {exc}",
        )


@router.get("/jobs/{job_id}", response_model=JobStatus)
async def ocr_job_status(job_id: str) -> JobStatus:
    try:
        from services.common.celery_app import celery_app
        task = celery_app.AsyncResult(job_id)
        progress = None
        if task.info and isinstance(task.info, dict):
            progress = task.info.get("progress")
        return JobStatus(
            job_id=job_id,
            status=task.status,
            message=str(task.info) if task.failed() else None,
            progress=progress,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Job {job_id} not found. It may have expired or never existed. Error: {exc}",
        )


@router.get("/jobs/{job_id}/result", response_model=JobResult)
async def ocr_job_result(job_id: str) -> JobResult:
    try:
        from services.common.celery_app import celery_app
        task = celery_app.AsyncResult(job_id)

        if task.status == "SUCCESS":
            return JobResult(job_id=job_id, status="SUCCESS", result=task.result)
        if task.status == "FAILURE":
            return JobResult(job_id=job_id, status="FAILURE", error=str(task.result))
        if task.status == "REVOKED":
            return JobResult(job_id=job_id, status="REVOKED", error="Job was cancelled")
        return JobResult(job_id=job_id, status=task.status)

    except Exception as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Job {job_id} not found. Error: {exc}",
        )


@router.post("/jobs/{job_id}/retry", response_model=JobStatus)
async def ocr_job_retry(job_id: str) -> JobStatus:
    try:
        from services.common.celery_app import celery_app
        from tasks import process_image_async

        old = celery_app.AsyncResult(job_id)
        if old.status not in ("FAILURE", "REVOKED"):
            return JobStatus(
                job_id=job_id,
                status=old.status,
                message="Job is not in a failed state; cannot retry. "
                        f"Current status is '{old.status}'.",
            )

        kwargs = old.kwargs or {}
        new_task = process_image_async.delay(
            kwargs.get("path", kwargs.get("file_path", "")),
            kwargs.get("filename", "unknown"),
        )
        return JobStatus(
            job_id=new_task.id,
            status="PENDING",
            message=f"Retry enqueued (original job_id={job_id})",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Retry failed: {exc}",
        )


@router.post("/jobs/{job_id}/cancel", response_model=JobStatus)
async def ocr_job_cancel(job_id: str) -> JobStatus:
    try:
        from services.common.celery_app import celery_app

        task = celery_app.AsyncResult(job_id)
        if task.status in ("SUCCESS", "FAILURE", "REVOKED"):
            return JobStatus(
                job_id=job_id,
                status=task.status,
                message=f"Cannot cancel job in '{task.status}' state",
            )

        task.revoke(terminate=True)
        return JobStatus(
            job_id=job_id,
            status="REVOKED",
            message=f"Job {job_id} cancelled",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Failed to cancel job {job_id}: {exc}",
        )


def _save_temp(content: bytes, suffix: str) -> str:
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(content)
        return tmp.name
