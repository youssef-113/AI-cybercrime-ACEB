import asyncio
import time
import os
import sys
import logging
from typing import Optional, Dict, Any, List

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
OCR_DIR = os.path.join(PROJECT_ROOT, "ocr")
VERIFICATION_DIR = os.path.join(PROJECT_ROOT, "verification")
RAG_DIR = os.path.join(PROJECT_ROOT, "rag")
PDF_DIR = os.path.join(PROJECT_ROOT, "pdf")

for p in [PROJECT_ROOT, OCR_DIR, VERIFICATION_DIR, RAG_DIR, PDF_DIR]:
    if p not in sys.path:
        sys.path.insert(0, p)

from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("integrated")

# ─────────────────────────────────────────────────────────────────────────────
# DEPRECATION NOTICE
# integrated_service.py (port 8002) is a legacy standalone service.
# All routes are now available in the main API gateway (api/main.py, port 8000)
# which enforces authentication, audit logging, and security headers.
#
# In production:
#   - Set INTEGRATED_SERVICE_DISABLED=true to refuse all requests
#   - OR restrict this port to localhost/internal network only (recommended)
# ─────────────────────────────────────────────────────────────────────────────
_DISABLED = os.getenv("INTEGRATED_SERVICE_DISABLED", "false").lower() == "true"
_INTERNAL_ONLY = os.getenv("INTEGRATED_SERVICE_INTERNAL_ONLY", "false").lower() == "true"
_ALLOWED_HOSTS = {"127.0.0.1", "::1", "localhost"}

app = FastAPI(
    title="[DEPRECATED] Integrated OCR + RAG + Verification Service",
    version="2.1.0",
    description=(
        "⚠️ DEPRECATED: This service is unauthenticated. "
        "Use the main API gateway on port 8000 instead."
    ),
)

_raw_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://localhost:3000")
_ALLOWED_ORIGINS = [o.strip() for o in _raw_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Session-ID", "X-Tenant-ID", "Accept"],
)


from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request as StarletteRequest
from starlette.responses import JSONResponse as StarletteJSON


class IntegratedServiceGuard(BaseHTTPMiddleware):
    """Block requests if service is disabled or restricted to internal-only."""
    async def dispatch(self, request: StarletteRequest, call_next):
        if _DISABLED:
            return StarletteJSON(
                {"detail": "This service is disabled. Use the API gateway on port 8000."},
                status_code=503,
            )
        if _INTERNAL_ONLY:
            client_host = request.client.host if request.client else ""
            if client_host not in _ALLOWED_HOSTS:
                logger.warning(f"Blocked external request to deprecated service from {client_host}")
                return StarletteJSON(
                    {"detail": "This service is restricted to internal use only."},
                    status_code=403,
                )
        return await call_next(request)


app.add_middleware(IntegratedServiceGuard)

@app.get("/")
async def root():
    return {
        "message": "Integrated OCR + RAG + Verification Service",
        "version": "2.1.0",
        "docs": "/docs",
        "endpoints": {
            "health": "/health",
            "analyze": "/analyze (POST - multipart file upload with full workflow)",
            "analyze_with_verification": "/analyze/verify (POST - with verification step)",
            "query": "/query (POST - JSON query only)",
            "reports": "/reports (GET - list reports)",
            "export_report": "/reports/{case_id}/pdf (GET - download PDF report)",
        },
        "workflow": "OCR \u2192 Classification \u2192 RAG \u2192 Verification \u2192 PDF Export"
    }


class IntegratedRequest(BaseModel):
    query: Optional[str] = None
    crime_type: Optional[str] = None
    top_k: int = 5
    tenant_id: str = "default"


class LawArticle(BaseModel):
    article_number: str
    law: str
    text: str
    relevance_score: float
    penalty_ar: Optional[str] = None
    summary: Optional[str] = None


class EntityCollection(BaseModel):
    persons: List[str] = []
    phones: List[str] = []
    emails: List[str] = []
    urls: List[str] = []
    social_accounts: List[str] = []
    bank_accounts: List[str] = []
    iban: List[str] = []
    amounts: List[str] = []
    dates: List[str] = []


class TimelineEvent(BaseModel):
    date: str
    event: str
    confidence: float = 0.0


class OCRResult(BaseModel):
    document_language: str
    crime_type: str
    confidence: float
    summary: str
    entities: EntityCollection
    timeline: List[TimelineEvent]
    raw_text: str
    clean_text: str


class VerificationRound(BaseModel):
    round: int
    attacker_challenge: str
    judge_decision: str
    status: str
    articles_cited: List[str] = []
    claims_to_drop: List[str] = []
    confidence: Optional[float] = None
    latency_ms: Optional[int] = None


class VerificationResult(BaseModel):
    case_id: str
    status: str
    rounds: int
    round_details: List[VerificationRound]
    final_score: int
    score_breakdown: Dict[str, Any]
    grade: str
    timeline: Dict[str, Any]
    verification_latency_ms: float


class IntegratedResponse(BaseModel):
    ocr_results: OCRResult
    relevant_laws: List[LawArticle]
    rag_latency_ms: float
    total_latency_ms: float
    citation_validation: Optional[Dict[str, Any]] = None
    verification: Optional[VerificationResult] = None
    report_pdf: Optional[str] = None


# ── Helpers ──────────────────────────────────────────────────────────

def _run_ocr(content: bytes, filename: str) -> tuple:
    from ocr.ocr_engine import get_ocr_engine
    from ocr.reasoning import reason_text, build_ocr_response
    from ocr.arabic_utils import normalize_arabic_text

    if filename.lower().endswith(".txt"):
        text = content.decode("utf-8", errors="ignore")
        clean_text = normalize_arabic_text(text)
        qwen_data = reason_text(clean_text) if clean_text.strip() else None
        ocr_response = build_ocr_response(text, clean_text, qwen_data)
    else:
        ocr_engine = get_ocr_engine()
        ocr_result = ocr_engine.extract_text(content, filename)
        if not ocr_result.text:
            raise HTTPException(status_code=400, detail="OCR failed to extract text from image")
        clean_text = normalize_arabic_text(ocr_result.text)
        qwen_data = reason_text(clean_text) if clean_text.strip() else None
        ocr_response = build_ocr_response(ocr_result.text, clean_text, qwen_data)

    ocr_results = OCRResult(
        document_language=ocr_response.document_language,
        crime_type=ocr_response.crime_type,
        confidence=ocr_response.confidence,
        summary=ocr_response.summary,
        entities=EntityCollection(**ocr_response.entities.model_dump()),
        timeline=[TimelineEvent(**t.model_dump()) for t in ocr_response.timeline],
        raw_text=ocr_response.raw_text,
        clean_text=ocr_response.clean_text,
    )
    return ocr_results, ocr_response


def _run_rag(ocr_results: OCRResult, top_k: int, tenant_id: str, classification: dict) -> tuple:
    from rag.retriever import retrieve_and_validate
    from rag.citations import validate_citations

    query = f"{ocr_results.crime_type}: {ocr_results.clean_text[:500]}" if ocr_results.crime_type else ocr_results.clean_text[:500]

    retrieval_result = retrieve_and_validate(
        query=query, top_k=top_k * 2,
        tenant_id=tenant_id, crime_type=ocr_results.crime_type,
    )

    relevant_laws = []
    for r in retrieval_result.get("results", [])[:top_k]:
        meta = r.metadata or {}
        relevant_laws.append(LawArticle(
            article_number=str(meta.get("article_number", "Unknown")),
            law=str(meta.get("law", "Unknown")),
            text=r.text,
            relevance_score=float(r.combined_score),
            penalty_ar=meta.get("penalty_ar"),
            summary=meta.get("summary"),
        ))

    citation_validation = None
    if relevant_laws:
        citation_validation = validate_citations(
            [law.model_dump() for law in relevant_laws],
            ocr_results.crime_type, tenant_id,
        )

    return relevant_laws, citation_validation


async def _run_verification(
    ocr_results: OCRResult, relevant_laws: list,
    filename: str, user_id: str = None, source_case_id: str = None, session_id: str = None,
) -> tuple:
    import uuid
    from verification.graph import run_verification_graph
    from verification.database import VerificationStore as SQLiteStore

    store = SQLiteStore()
    case_id = str(uuid.uuid4())

    verification_data = await run_verification_graph(
        evidence_text=ocr_results.clean_text,
        entities=ocr_results.entities.model_dump(),
        classification={
            "crime_type": ocr_results.crime_type,
            "confidence": ocr_results.confidence,
            "document_language": ocr_results.document_language,
        },
        articles=[law.model_dump() for law in relevant_laws],
        evidence_blocks=[{
            "text": ocr_results.clean_text,
            "normalized_text": ocr_results.clean_text,
            "confidence": ocr_results.confidence,
            "entities": ocr_results.entities.model_dump(),
            "file_name": filename,
        }],
        case_id=case_id, store=store,
        user_id=user_id, source_case_id=source_case_id, session_id=session_id,
    )

    verification_result = VerificationResult(
        case_id=case_id,
        status=verification_data["final_status"],
        rounds=verification_data["rounds"],
        round_details=[
            VerificationRound(
                round=r.get("round", 0),
                attacker_challenge=r.get("attacker_challenge", ""),
                judge_decision=r.get("judge_decision", ""),
                status=r.get("status", ""),
                articles_cited=r.get("articles_cited", []),
                claims_to_drop=r.get("claims_to_drop", []),
                confidence=r.get("confidence"),
                latency_ms=r.get("latency_ms"),
            ) for r in verification_data.get("details", [])
        ],
        final_score=verification_data["final_score"],
        score_breakdown=verification_data["score_breakdown"],
        grade=verification_data["grade"],
        timeline=verification_data["timeline"],
        verification_latency_ms=0.0,
    )

    return verification_result, case_id


def _generate_pdf_report(case_id: str, filename: str, ocr_results: OCRResult,
                          relevant_laws: list, verification: VerificationResult) -> str:
    from pdf.generate import generate_complaint_pdf
    import os

    outputs_dir = os.getenv("OUTPUTS_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "outputs"))
    os.makedirs(outputs_dir, exist_ok=True)

    # Prepare timeline data for PDF
    timeline_data = []
    if verification and verification.timeline:
        for event in verification.timeline.get("events", []):
            timeline_data.append({
                "date": event.get("date_raw", ""),
                "event": event.get("event_summary", ""),
            })

    # Prepare law articles for PDF
    law_articles_data = []
    for law in relevant_laws:
        law_articles_data.append({
            "article_number": law.article_number,
            "law": law.law,
            "text": law.text[:500],  # Truncate for PDF
            "penalty_ar": law.penalty_ar,
        })

    # Generate PDF
    pdf_bytes = generate_complaint_pdf(
        case_id=case_id,
        crime_type=ocr_results.crime_type,
        evidence_summary=ocr_results.summary,
        timeline=timeline_data,
        law_articles=law_articles_data,
        score=verification.final_score if verification else 0,
        grade=verification.grade if verification else "C",
        complainant_name=ocr_results.entities.persons[0] if ocr_results.entities.persons else "Unknown",
        language=ocr_results.document_language,
    )

    # Save PDF
    pdf_filename = f"{case_id}_report.pdf"
    pdf_path = os.path.join(outputs_dir, pdf_filename)
    with open(pdf_path, "wb") as f:
        f.write(pdf_bytes)

    logger.info(f"PDF report generated: {pdf_path}")
    return pdf_path


# ── Endpoints ────────────────────────────────────────────────────────


@app.get("/health")
async def health():
    ocr_ok = rag_ok = verification_ok = pdf_ok = False

    try:
        from ocr.ocr_engine import get_ocr_engine
        get_ocr_engine()
        ocr_ok = True
    except Exception as e:
        logger.warning("OCR check: %s", e)

    try:
        from rag.config import config
        rag_ok = True
    except Exception as e:
        logger.warning("RAG check: %s", e)

    try:
        from verification.graph import run_verification_graph
        verification_ok = True
    except Exception as e:
        logger.warning("Verification check: %s", e)

    try:
        from pdf.generate import generate_complaint_pdf
        pdf_ok = True
    except Exception as e:
        logger.warning("PDF generation check: %s", e)

    overall = "healthy" if (ocr_ok and rag_ok) else "degraded"
    return {
        "status": overall,
        "service": "integrated",
        "version": "2.1.0",
        "components": {
            "ocr": "ok" if ocr_ok else "unavailable",
            "rag": "ok" if rag_ok else "unavailable",
            "verification": "ok" if verification_ok else "unavailable",
            "pdf": "ok" if pdf_ok else "unavailable",
        },
        "endpoints": {
            "analyze": "POST /analyze (multipart upload)",
            "analyze_with_verification": "POST /analyze/verify (with verification)",
            "query": "POST /query (JSON)",
            "reports": "GET /reports",
            "export_report": "GET /reports/{case_id}/pdf",
        },
    }


@app.post("/analyze", response_model=IntegratedResponse)
async def analyze_document(file: UploadFile = File(...), top_k: int = 5, tenant_id: str = "default"):
    start_time = time.time()
    content = await file.read()

    ocr_results, _ = _run_ocr(content, file.filename or "upload")

    rag_start = time.time()
    relevant_laws, citation_validation = _run_rag(ocr_results, top_k, tenant_id, {})
    rag_latency = (time.time() - rag_start) * 1000

    total_latency = (time.time() - start_time) * 1000

    return IntegratedResponse(
        ocr_results=ocr_results,
        relevant_laws=relevant_laws,
        rag_latency_ms=round(rag_latency, 2),
        total_latency_ms=round(total_latency, 2),
        citation_validation=citation_validation,
    )


@app.post("/analyze/verify", response_model=IntegratedResponse)
async def analyze_with_verification(
    file: UploadFile = File(...),
    top_k: int = 5,
    tenant_id: str = "default",
    user_id: Optional[str] = None,
    source_case_id: Optional[str] = None,
    session_id: Optional[str] = None,
):
    start_time = time.time()
    content = await file.read()
    filename = file.filename or "upload"

    ocr_results, _ = _run_ocr(content, filename)

    rag_start = time.time()
    relevant_laws, citation_validation = _run_rag(ocr_results, top_k, tenant_id, {})
    rag_latency = (time.time() - rag_start) * 1000

    verification_result = None
    case_id = ""
    try:
        verification_result, case_id = await _run_verification(
            ocr_results, relevant_laws, filename,
            user_id=user_id, source_case_id=source_case_id, session_id=session_id,
        )
    except Exception as e:
        logger.error("Verification failed: %s", e)

    pdf_path = None
    if case_id:
        try:
            pdf_path = _generate_pdf_report(case_id, filename, ocr_results, relevant_laws, verification_result)
        except Exception as e:
            logger.error("PDF report generation failed: %s", e)

    total_latency = (time.time() - start_time) * 1000

    return IntegratedResponse(
        ocr_results=ocr_results,
        relevant_laws=relevant_laws,
        rag_latency_ms=round(rag_latency, 2),
        total_latency_ms=round(total_latency, 2),
        citation_validation=citation_validation,
        verification=verification_result,
        report_pdf=pdf_path,
    )


@app.post("/query")
async def query_only(request: IntegratedRequest):
    try:
        from rag.retriever import retrieve_and_validate
        from rag.citations import validate_citations

        query = f"{request.crime_type}: {request.query}" if request.crime_type else request.query

        retrieval_result = retrieve_and_validate(
            query=query, top_k=request.top_k,
            tenant_id=request.tenant_id, crime_type=request.crime_type,
        )

        relevant_laws = []
        for r in retrieval_result.get("results", [])[:request.top_k]:
            meta = r.metadata or {}
            relevant_laws.append(LawArticle(
                article_number=str(meta.get("article_number", "Unknown")),
                law=str(meta.get("law", "Unknown")),
                text=r.text,
                relevance_score=float(r.combined_score),
                penalty_ar=meta.get("penalty_ar"),
                summary=meta.get("summary"),
            ))

        citation_validation = None
        if relevant_laws:
            citation_validation = validate_citations(
                [law.model_dump() for law in relevant_laws],
                request.crime_type, request.tenant_id,
            )

        return {"relevant_laws": relevant_laws, "citation_validation": citation_validation, "query": query}

    except Exception as e:
        logger.error("Query failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Query failed: {e}")


@app.get("/reports")
async def list_reports():
    import os
    outputs_dir = os.getenv("OUTPUTS_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "outputs"))
    if not os.path.exists(outputs_dir):
        return {"reports": []}

    reports = []
    for filename in os.listdir(outputs_dir):
        if filename.endswith(".pdf"):
            filepath = os.path.join(outputs_dir, filename)
            case_id = filename.replace("_report.pdf", "")
            reports.append({
                "case_id": case_id,
                "filename": filename,
                "path": filepath,
                "size_bytes": os.path.getsize(filepath),
                "created_at": os.path.getctime(filepath),
            })

    return {"reports": sorted(reports, key=lambda x: x["created_at"], reverse=True)}


@app.get("/reports/{case_id}/pdf")
async def export_report_pdf(case_id: str):
    import os
    outputs_dir = os.getenv("OUTPUTS_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "outputs"))
    pdf_filename = f"{case_id}_report.pdf"
    pdf_path = os.path.join(outputs_dir, pdf_filename)

    if not os.path.exists(pdf_path):
        raise HTTPException(status_code=404, detail=f"Report for case {case_id} not found")

    return FileResponse(pdf_path, media_type="application/pdf", filename=pdf_filename)


@app.get("/reports/{case_id}/download")
async def download_report(case_id: str):
    import os
    outputs_dir = os.getenv("OUTPUTS_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "outputs"))
    pdf_filename = f"{case_id}_report.pdf"
    pdf_path = os.path.join(outputs_dir, pdf_filename)

    if not os.path.exists(pdf_path):
        raise HTTPException(status_code=404, detail=f"Report for case {case_id} not found")

    return FileResponse(pdf_path, media_type="application/pdf", filename=pdf_filename)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8002)
