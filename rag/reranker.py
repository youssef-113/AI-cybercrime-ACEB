"""Async Cross-Encoder reranker with preserved retrieval scores and ranks."""

import asyncio
import logging
import math
import threading
from copy import copy
from typing import List, Optional

from .config import config
from .retriever import RetrievalResult

logger = logging.getLogger("rag.reranker")

_reranker_model = None
_model_lock = threading.Lock()
_inference_lock = threading.Lock()


def _load_model():
    """Load model once; serialize initialization across concurrent requests."""
    global _reranker_model
    if _reranker_model is not None:
        return _reranker_model
    with _model_lock:
        if _reranker_model is None:
            from sentence_transformers import CrossEncoder
            _reranker_model = CrossEncoder(config.reranker.model_name)
            logger.info("Cross-encoder loaded: %s", config.reranker.model_name)
    return _reranker_model


async def _get_reranker():
    if not config.reranker.enabled:
        return None
    try:
        return await asyncio.to_thread(_load_model)
    except Exception:
        logger.exception("Failed to load cross-encoder")
        return None


def _predict(model, pairs):
    """Prevent simultaneous inference on the shared model instance."""
    with _inference_lock:
        return model.predict(pairs, show_progress_bar=False)


async def rerank(
    query: str,
    results: List[RetrievalResult],
    top_n: Optional[int] = None,
) -> List[RetrievalResult]:
    """Rerank candidates without mutating inputs or overwriting retrieval scores."""
    if not results:
        return []

    if top_n is None:
        top_n = config.reranker.top_n
    if top_n <= 0:
        return []

    candidates = [copy(result) for result in results]
    for rank, result in enumerate(candidates, start=1):
        if result.retrieval_rank is None:
            result.retrieval_rank = rank
        result.reranker_score = None
        result.reranker_rank = None

    # A separate list preserves retrieval order for all failure paths.
    original_order = list(candidates)

    if not config.reranker.enabled:
        return original_order[:top_n]

    model = await _get_reranker()
    if model is None:
        return original_order[:top_n]

    pairs = [(query, result.text or "") for result in candidates]

    try:
        scores = await asyncio.to_thread(_predict, model, pairs)
        if len(scores) != len(candidates):
            raise ValueError("Cross-encoder returned an unexpected number of scores")

        parsed_scores = [float(score) for score in scores]
        if not all(math.isfinite(score) for score in parsed_scores):
            raise ValueError("Cross-encoder returned a non-finite score")

        for result, score in zip(candidates, parsed_scores):
            result.reranker_score = score

        candidates.sort(key=lambda result: result.reranker_score, reverse=True)
        for rank, result in enumerate(candidates, start=1):
            result.reranker_rank = rank

        logger.debug("Reranked %d candidates; returning %d", len(candidates), min(top_n, len(candidates)))
        return candidates[:top_n]
    except Exception:
        logger.exception("Reranking failed; restoring retrieval order")
        for result in original_order:
            result.reranker_score = None
            result.reranker_rank = None
        return original_order[:top_n]
