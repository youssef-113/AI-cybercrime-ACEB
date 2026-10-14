"""RAG Service - Production Legal Retrieval Pipeline

Architecture: Separate ingestion and query pipelines, each scaling independently.

Query path:
API Gateway -> Semantic Cache -> Query Rewriter -> Hybrid Retriever -> Cross-Encoder Reranker -> Response

Ingestion path:
Document Upload -> Parse -> Chunk -> Embed -> Index -> ChromaDB
"""

import asyncio
import time
import logging
import json
import uuid
import threading
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Dict, Any

from fastapi import APIRouter, HTTPException, BackgroundTasks
from pydantic import BaseModel, Field

from .config import config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__file__)

router = APIRouter(prefix="/rag")


class RetrieveRequest(BaseModel):
    query: str
    crime_type: str = ""
    top_k: int = Field(default=5, ge=1, le=100)
    tenant_id: str = "default"
    transform_strategy: str = "auto"
    user_id: Optional[str] = None  # For retrieval_logs tracking
    session_id: Optional[str] = None  # For retrieval_logs tracking


class LawArticle(BaseModel):
    article_number: str
    law: str
    text: str
    relevance_score: float
    penalty_ar: Optional[str] = None
    summary: Optional[str] = None
    keywords: Any = ""
    chunk_type: Optional[str] = None
    parent_text: Optional[str] = None


class CitationValidationResult(BaseModel):
    valid: List[Dict[str, Any]] = Field(default_factory=list)
    invalid: List[Dict[str, Any]] = Field(default_factory=list)
    status: str = "PASSED"  # PASSED | FAILED
    validation_details: Dict[str, Any] = Field(default_factory=dict)


class RetrieveResponse(BaseModel):
    articles: List[LawArticle]
    cache_hit: bool = False
    cache_source: Optional[str] = None
    query_strategy: str = "none"
    latency_ms: float = 0.0
    citation_validation_status: Optional[CitationValidationResult] = None


class IndexRequest(BaseModel):
    articles: List[Dict[str, Any]]
    tenant_id: str = "default"
    async_ingest: bool = False
    user_id: Optional[str] = None  # For document ownership tracking
    case_id: Optional[str] = None  # For linking to cases


class IndexResponse(BaseModel):
    indexed: int
    articles_processed: int
    chunks_created: int
    collection: str
    tenant_id: str
    task_id: Optional[str] = None


class FaithfulnessRequest(BaseModel):
    query: str
    answer: str
    citations: List[Dict[str, Any]] = Field(default_factory=list)


class FaithfulnessResponse(BaseModel):
    faithfulness_score: float
    has_citations: bool
    num_citations: int
    hallucination_risk: str


@router.get("/health")
def health():
    redis_ok  = False
    chroma_ok = False
    celery_ok = False

    try:
        from services.common.cache import cache
        redis_ok = cache.enabled
    except Exception:
        redis_ok = False

    try:
        import chromadb
        from .config import config
        persist_dir = config.chroma.persist_directory
        import os
        if not os.path.isabs(persist_dir):
            base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            persist_dir = os.path.join(base, persist_dir)
        client = chromadb.PersistentClient(path=persist_dir)
        collection = client.get_or_create_collection(name=config.chroma.collection_name)
        collection.count()
        chroma_ok = True
        chroma_stats = {"status": "ok", "document_count": collection.count()}
    except Exception as e:
        chroma_stats = {"status": "error", "error": str(e)}
        chroma_ok = False

    try:
        from services.common.celery_app import celery_app
        insp      = celery_app.control.inspect(timeout=1)
        celery_ok = insp is not None and insp.active() is not None
    except Exception:
        celery_ok = False

    overall = "healthy" if chroma_ok else "degraded"
    return {
        "status":     overall,
        "service":    "rag",
        "version":    "2.0.0",
        "vector_db":  "chromadb",
        "chroma":     "ok"          if chroma_ok  else "unavailable",
        "redis":      "ok"          if redis_ok   else "unavailable",
        "celery":     "ok"          if celery_ok  else "unavailable",
        "chroma_stats": chroma_stats,
    }


@router.get("/stats")
def get_stats():
    from .cache import get_cache_stats
    from .observability import get_metrics_summary
    from .retriever import get_retriever_stats

    return {
        "config": {
            "vector_db": f"chromadb_{config.chroma.client_type}",
            "chroma_client_type": config.chroma.client_type,
            "chroma_persist_directory": config.chroma.persist_directory if config.chroma.client_type == "persistent" else "",
            "chroma_cloud_tenant": config.chroma.cloud_tenant if config.chroma.client_type == "cloud" else "",
            "chroma_cloud_database": config.chroma.cloud_database if config.chroma.client_type == "cloud" else "",
            "chroma_collection": config.chroma.collection_name,
            "embedding_model": config.embedding.model_name,
            "chunk_size": config.chunking.chunk_size,
            "chunk_overlap": config.chunking.chunk_overlap,
            "reranker_enabled": config.reranker.enabled,
            "semantic_cache_enabled": config.cache.semantic_cache_enabled,
            "multi_tenant_enabled": config.multi_tenant.enabled,
            "hyde_enabled": config.query_transform.hyde_enabled,
            "rag_fusion_enabled": config.query_transform.rag_fusion_enabled,
        },
        "retriever": get_retriever_stats(),
        "cache": get_cache_stats(),
        "metrics": get_metrics_summary(),
    }


# Trace storage is intended for local development/evaluation. Avoid recording PII.
TRACE_PATH = Path(__file__).resolve().parent / "logs" / "retrieval_traces.jsonl"
_trace_lock = threading.Lock()
RRF_K = 60


def _article_key(result):
    meta = result.metadata or {}
    # A canonical article identifier is preferable to an ambiguous article number.
    canonical = meta.get("canonical_article_id") or meta.get("article_id")
    if canonical:
        return ("canonical", str(canonical))
    law = str(meta.get("law") or "").strip()
    number = str(meta.get("article_number") or "").strip()
    if law and number:
        return ("law_article", law, number)
    return ("chunk", str(result.id))


def _fuse_results(result_lists):
    """Deduplicate within each query; use RRF for multi-query ranking."""
    selected = {}
    scores = defaultdict(float)
    for result_list in result_lists:
        seen = set()
        for rank, result in enumerate(result_list, start=1):
            key = _article_key(result)
            if key in seen:
                continue
            seen.add(key)
            scores[key] += 1.0 / (RRF_K + rank)
            if key not in selected or result.combined_score > selected[key].combined_score:
                selected[key] = result
    merged = list(selected.values())
    if len(result_lists) > 1:
        merged.sort(key=lambda r: (scores[_article_key(r)], r.combined_score), reverse=True)
    else:
        merged.sort(key=lambda r: r.combined_score, reverse=True)
    for rank, result in enumerate(merged, start=1):
        result.retrieval_rank = rank
        # The dataclass may not yet declare fusion_score; trace can still read it.
        result.fusion_score = scores[_article_key(result)] if len(result_lists) > 1 else None
    return merged


def _result_trace(result):
    meta = result.metadata or {}
    return {
        "id": result.id,
        "law": meta.get("law"),
        "article_number": meta.get("article_number"),
        "vector_score": result.vector_score,
        "bm25_score": result.bm25_score,
        "combined_score": result.combined_score,
        "fusion_score": getattr(result, "fusion_score", None),
        "retrieval_rank": result.retrieval_rank,
        "reranker_score": result.reranker_score,
        "reranker_rank": result.reranker_rank,
    }


def _append_trace(trace):
    TRACE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _trace_lock:
        with TRACE_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(trace, ensure_ascii=False, default=str) + "\n")


@router.post("/retrieve", response_model=RetrieveResponse)
async def retrieve(request: RetrieveRequest):
    start = time.perf_counter()
    request_id = str(uuid.uuid4())
    enhanced_query = (
        f"{request.crime_type}: {request.query}" if request.crime_type else request.query
    )
    from .citations import validate_citations

    # Cache hit bypasses retrieval and reranking. Cache hits do not produce a
    # new retrieval trace; disable the cache when benchmarking retrieval quality.
    try:
        from .cache import lookup
        cached = await asyncio.to_thread(lookup, enhanced_query, request.tenant_id)
        if cached:
            cached_articles = cached.response.get("articles", [])
            validation = await asyncio.to_thread(
                validate_citations, cached_articles, request.crime_type, request.tenant_id
            )
            return RetrieveResponse(
                articles=[LawArticle(**a) for a in cached_articles],
                cache_hit=True,
                cache_source=cached.source,
                query_strategy="cache",
                latency_ms=round((time.perf_counter() - start) * 1000, 2),
                citation_validation_status=CitationValidationResult(**validation),
            )
    except Exception as exc:
        logger.warning("Cache lookup failed: %s", exc)

    strategy_used = "none"
    vector_queries = [enhanced_query]
    keyword_queries = [enhanced_query]
    if request.transform_strategy != "none":
        try:
            from .query_transform import transform_query
            transformed = await transform_query(enhanced_query, request.transform_strategy)
            strategy_used = transformed["strategy"]
            vector_queries = transformed.get("vector_queries", transformed["queries"])
            keyword_queries = transformed.get("keyword_queries", transformed["queries"])
        except Exception as exc:
            logger.warning("Query transformation failed; using original query: %s", exc)

    try:
        from .retriever import hybrid_retrieve
        tasks = []
        for index, vector_query in enumerate(vector_queries):
            keyword_query = (
                keyword_queries[index] if index < len(keyword_queries) else enhanced_query
            )
            tasks.append(asyncio.to_thread(
                hybrid_retrieve,
                query=vector_query,
                top_k=request.top_k * 2,
                tenant_id=request.tenant_id,
                keyword_query=keyword_query,
            ))
        result_lists = await asyncio.gather(*tasks)
    except Exception as exc:
        logger.exception("Hybrid retrieval failed")
        raise HTTPException(status_code=503, detail="Retrieval service unavailable") from exc

    retrieved = _fuse_results(result_lists)
    before_reranking = [_result_trace(r) for r in retrieved]
    final_results = retrieved[:request.top_k]
    reranker_applied = False
    try:
        from .reranker import rerank
        # rerank must be the async implementation using asyncio.to_thread internally.
        final_results = await rerank(request.query, retrieved, top_n=request.top_k)
        reranker_applied = any(r.reranker_score is not None for r in final_results)
    except Exception as exc:
        logger.warning("Reranking failed; retaining retrieval order: %s", exc)
        final_results = retrieved[:request.top_k]

    articles = []
    for r in final_results:
        meta = r.metadata or {}
        articles.append(LawArticle(
            article_number=str(meta.get("article_number") or "Unknown"),
            law=str(meta.get("law") or "Unknown"),
            text=r.text,
            # Backward compatibility: this is still the hybrid retrieval score.
            relevance_score=float(r.combined_score),
            penalty_ar=meta.get("penalty_ar"),
            summary=meta.get("summary"),
            keywords=meta.get("keywords", ""),
            chunk_type=meta.get("chunk_type"),
            parent_text=getattr(r, "parent_text", None),
        ))

    articles_dicts = [a.model_dump() for a in articles]
    validation = await asyncio.to_thread(
        validate_citations, articles_dicts, request.crime_type, request.tenant_id
    )
    latency = (time.perf_counter() - start) * 1000

    trace = {
        "request_id": request_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "query": request.query,
        "tenant_id": request.tenant_id,
        "strategy": strategy_used,
        "vector_queries": vector_queries,
        "keyword_queries": keyword_queries,
        "retrieved_results": before_reranking,
        "reranked_results": [_result_trace(r) for r in final_results],
        "reranker_applied": reranker_applied,
        "cache_hit": False,
        "latency_ms": round(latency, 2),
    }
    try:
        await asyncio.to_thread(_append_trace, trace)
    except Exception as exc:
        logger.warning("Retrieval trace logging failed: %s", exc)

    try:
        from .observability import record_retrieval, RetrievalMetric
        metric = RetrievalMetric(
            timestamp=time.time(),
            query=request.query,
            tenant_id=request.tenant_id,
            strategy=strategy_used,
            num_results=len(articles),
            top_score=articles[0].relevance_score if articles else 0.0,
            avg_score=(sum(a.relevance_score for a in articles) / len(articles)) if articles else 0.0,
            cache_hit=False,
            latency_ms=latency,
            reranker_applied=reranker_applied,
            query_transformed=strategy_used != "none",
        )
        await asyncio.to_thread(record_retrieval, metric)
    except Exception as exc:
        logger.warning("Metrics recording failed: %s", exc)

    if articles:
        try:
            from .cache import store
            await asyncio.to_thread(
                store, enhanced_query, {"articles": articles_dicts}, request.tenant_id
            )
        except Exception as exc:
            logger.warning("Cache store failed: %s", exc)

    return RetrieveResponse(
        articles=articles,
        cache_hit=False,
        cache_source=None,
        query_strategy=strategy_used,
        latency_ms=round(latency, 2),
        citation_validation_status=CitationValidationResult(**validation),
    )


@router.post("/index", response_model=IndexResponse)
async def index_articles(request: IndexRequest, background_tasks: BackgroundTasks):
    """Index law articles into ChromaDB."""

    if not request.articles:
        raise HTTPException(status_code=400, detail="No articles provided")

    if request.async_ingest:
        try:
            from .ingestion import get_celery_app

            celery_app = get_celery_app()

            if celery_app:
                task = celery_app.send_task(
                    "ingestion.index_articles",
                    args=[request.articles, request.tenant_id],
                    queue="ingestion",
                )

                return IndexResponse(
                    indexed=0,
                    articles_processed=len(request.articles),
                    chunks_created=0,
                    collection=config.chroma.collection_name,
                    tenant_id=request.tenant_id,
                    task_id=task.id,
                )

        except Exception as e:
            logger.warning(f"Celery queue failed, falling back to sync: {e}")

    try:
        from .ingestion import index_articles as ingest_articles

        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None, ingest_articles, request.articles, request.tenant_id
        )

        return IndexResponse(
            indexed=result.get("indexed", 0),
            articles_processed=result.get("articles_processed", 0),
            chunks_created=result.get("chunks_created", 0),
            collection=result.get("collection", config.chroma.collection_name),
            tenant_id=request.tenant_id,
        )

    except Exception as e:
        logger.error(f"Ingestion failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/index/document")
async def index_single_document(document: Dict[str, Any], tenant_id: str = "default"):
    """Index a single document into ChromaDB."""

    from .ingestion import index_articles as ingest_articles

    try:
        result = ingest_articles([document], tenant_id)
        return result

    except Exception as e:
        logger.error(f"Document indexing failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/faithfulness", response_model=FaithfulnessResponse)
def check_faithfulness(request: FaithfulnessRequest):
    from .observability import check_faithfulness

    result = check_faithfulness(
        request.query,
        request.answer,
        request.citations,
    )

    return FaithfulnessResponse(
        faithfulness_score=result.faithfulness_score,
        has_citations=result.has_citations,
        num_citations=result.num_citations,
        hallucination_risk=result.hallucination_risk,
    )


@router.get("/tenants")
def list_tenants():
    """List all tenant namespaces in ChromaDB."""

    if not config.multi_tenant.enabled:
        return {
            "tenants": [],
            "multi_tenant_enabled": False,
        }

    try:
        from .retriever import _get_chroma

        client = _get_chroma()
        collections = client.list_collections()

        tenant_collections = []

        for collection in collections:
            name = collection.name if hasattr(collection, "name") else str(collection)

            if name.startswith(config.multi_tenant.namespace_prefix):
                tenant_collections.append(name)

        tenants = [
            name.replace(config.multi_tenant.namespace_prefix, "")
            for name in tenant_collections
        ]

        return {
            "tenants": tenants,
            "multi_tenant_enabled": True,
        }

    except Exception as e:
        return {
            "tenants": [],
            "error": str(e),
        }


@router.delete("/collections/{tenant_id}")
async def delete_collection(tenant_id: str):
    """Delete a tenant's collection (admin only)."""
    if not config.multi_tenant.enabled:
        raise HTTPException(status_code=400, detail="Multi-tenant mode not enabled")

    collection_name = f"{config.multi_tenant.namespace_prefix}{tenant_id}"

    try:
        from .retriever import _get_chroma

        client = _get_chroma()
        client.delete_collection(collection_name)

        return {
            "deleted": True,
            "collection": collection_name,
        }

    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


class ValidateCitationsRequest(BaseModel):
    articles: List[Dict[str, Any]]
    crime_type: str = ""
    tenant_id: str = "default"


@router.post("/validate-citations", response_model=CitationValidationResult)
async def validate_citations_endpoint(request: ValidateCitationsRequest):
    """Validate that cited articles exist in ChromaDB with matching crime_type."""
    from .citations import validate_citations

    result = validate_citations(
        request.articles,
        request.crime_type,
        request.tenant_id
    )

    return CitationValidationResult(**result)



