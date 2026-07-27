"""Verification Service - Stage 4: Attacker + Judge Agents (LangGraph)"""
import logging
import os
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .graph import run_verification_graph
from .supabase_store import SupabaseVerificationStore
from .database import VerificationStore as SQLiteStore

logger = logging.getLogger("verification.main")

router = APIRouter(prefix="/verification")

import os as _os

if _os.getenv("SUPABASE_URL") and (_os.getenv("SUPABASE_SERVICE_KEY") or _os.getenv("SUPABASE_KEY")):
    store = SupabaseVerificationStore()
else:
    store = SQLiteStore()

MAX_EVIDENCE_LENGTH = int(os.getenv("VERIFICATION_MAX_EVIDENCE_LENGTH", str(50 * 1024)))
DEFAULT_MAX_ROUNDS = int(os.getenv("VERIFICATION_MAX_ROUNDS", "3"))
DEFAULT_PAGE_LIMIT = int(os.getenv("VERIFICATION_PAGE_LIMIT", "50"))


class VerificationRequest(BaseModel):
    evidence_text: str = Field(description="Raw evidence text to verify", max_length=MAX_EVIDENCE_LENGTH)
    extracted_entities: Dict[str, Any] = Field(description="Extracted entities from OCR")
    classification: Dict[str, Any] = Field(description="Crime classification result")
    retrieved_articles: List[Dict[str, Any]] = Field(description="Retrieved law articles")
    evidence_blocks: Optional[List[Dict[str, Any]]] = Field(default=[], description="Evidence blocks with metadata")
    case_id: Optional[str] = Field(default=None, description="Existing case ID for continuation")
    user_id: Optional[str] = Field(default=None, description="Authenticated user ID")
    source_case_id: Optional[str] = Field(default=None, description="Parent case ID")
    session_id: Optional[str] = Field(default=None, description="Chat session ID")
    max_rounds: Optional[int] = Field(default=DEFAULT_MAX_ROUNDS, ge=1, le=10, description="Max verification rounds (1-10)")


class VerificationRound(BaseModel):
    round: int = Field(description="Round number")
    attacker_challenge: str = Field(description="Attacker's challenge text")
    judge_decision: str = Field(description="Judge's decision reasoning")
    status: str = Field(description="Verification status for this round")
    articles_cited: List[str] = Field(default=[], description="Law articles cited")
    claims_to_drop: List[str] = Field(default=[], description="Claims dropped this round")
    confidence: Optional[float] = Field(default=None, description="Judge confidence score")
    latency_ms: Optional[int] = Field(default=None, description="Round latency in ms")


class VerificationResponse(BaseModel):
    case_id: str = Field(description="Unique case identifier")
    status: str = Field(description="Final verification status")
    rounds: int = Field(description="Total number of rounds")
    round_details: List[VerificationRound] = Field(description="Per-round details")
    final_score: int = Field(description="Evidence strength score (0-100)", ge=0, le=100)
    score_breakdown: Dict[str, Any] = Field(description="Score breakdown by factor")
    grade: str = Field(description="Evidence grade: STRONG/MEDIUM/WEAK")
    timeline: Dict[str, Any] = Field(description="Extracted timeline with gap analysis")


class CaseSummary(BaseModel):
    case_id: str = Field(description="Case identifier")
    user_id: Optional[str] = Field(default=None, description="User who created the case")
    source_case_id: Optional[str] = Field(default=None, description="Parent case ID")
    session_id: Optional[str] = Field(default=None, description="Session ID")
    crime_type: str = Field(description="Classified crime type")
    created_at: str = Field(description="Creation timestamp")
    final_status: Optional[str] = Field(default=None, description="Final verification status")
    final_score: Optional[int] = Field(default=None, description="Final evidence score")
    total_rounds: Optional[int] = Field(default=None, description="Total verification rounds")
    grade: Optional[str] = Field(default=None, description="Evidence grade")


class ErrorResponse(BaseModel):
    error: str = Field(description="Error message")
    detail: Optional[str] = Field(default=None, description="Detailed error information")
    code: str = Field(default="UNKNOWN_ERROR", description="Error code")


@router.get("/health")
def health() -> Dict[str, Any]:
    import os as _os

    db_ok = False
    llm_ok = False

    try:
        cases = store.list_cases(limit=1)
        db_ok = True
    except Exception:
        db_ok = False

    groq_key = _os.getenv("GROQ_API_KEY", "")
    if groq_key:
        try:
            import httpx as _httpx
            r = _httpx.get(
                "https://api.groq.com/openai/v1/models",
                headers={"Authorization": f"Bearer {groq_key}"},
                timeout=3.0,
            )
            llm_ok = r.status_code == 200
        except Exception:
            llm_ok = False
    else:
        ollama_url = _os.getenv("OLLAMA_BASE_URL", "http://ollama:11434")
        try:
            import httpx as _httpx
            r = _httpx.get(f"{ollama_url}/api/tags", timeout=3.0)
            llm_ok = r.status_code == 200
        except Exception:
            llm_ok = False

    store_type = "supabase" if "Supabase" in type(store).__name__ else "sqlite"
    overall = "healthy" if db_ok else "degraded"

    return {
        "status": overall,
        "service": "verification",
        "version": "2.1.0",
        "store": store_type,
        "database": "ok" if db_ok else "unavailable",
        "llm": "ok" if llm_ok else "unavailable",
    }


@router.post("/verify", response_model=VerificationResponse)
async def verify(request: VerificationRequest) -> VerificationResponse:
    if not request.evidence_text or not request.evidence_text.strip():
        raise HTTPException(
            status_code=400,
            detail="evidence_text is required and cannot be empty",
        )

    case_id = request.case_id or str(uuid.uuid4())

    try:
        result = await run_verification_graph(
            evidence_text=request.evidence_text,
            entities=request.extracted_entities,
            classification=request.classification,
            articles=request.retrieved_articles,
            evidence_blocks=request.evidence_blocks,
            case_id=case_id,
            store=store,
            max_rounds=request.max_rounds or DEFAULT_MAX_ROUNDS,
            user_id=request.user_id,
            source_case_id=request.source_case_id,
            session_id=request.session_id,
        )
    except Exception as e:
        logger.exception("Verification failed for case %s", case_id)
        raise HTTPException(
            status_code=500,
            detail=f"Verification process failed: {e}",
        )

    return VerificationResponse(
        case_id=case_id,
        status=result["final_status"],
        rounds=result["rounds"],
        round_details=result["details"],
        final_score=result["final_score"],
        score_breakdown=result["score_breakdown"],
        grade=result["grade"],
        timeline=result["timeline"],
    )


@router.get("/cases", response_model=List[CaseSummary])
def list_cases(
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=200, description="Page size"),
    offset: int = Query(default=0, ge=0, description="Page offset"),
    user_id: Optional[str] = Query(default=None, description="Filter by user ID"),
):
    try:
        return store.list_cases(limit=limit, offset=offset, user_id=user_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to list cases: {e}")


@router.get("/cases/{case_id}", response_model=CaseSummary)
def get_case(case_id: str) -> CaseSummary:
    summary = store.get_case_summary(case_id)
    if not summary:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found")
    return summary


@router.get("/cases/{case_id}/rounds")
def get_case_rounds(case_id: str):
    history = store.get_case_history(case_id)
    if not history:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found")
    return history


@router.get("/strategies/performance")
def strategy_performance() -> Dict[str, Any]:
    from .strategies import get_strategy_performance
    return get_strategy_performance()
