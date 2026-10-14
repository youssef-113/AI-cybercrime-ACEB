"""
Query Transformation - HyDE, RAG-Fusion, Step-Back Prompting.

LLM Provider:
- Ollama (default)
- Groq (fallback)

Supported strategies:
- none
- hyde
- fusion
- step_back
- auto
"""

import logging
import re
from typing import Any, Dict, List

import httpx

from .config import config


logger = logging.getLogger("rag.query_transform")

VALID_STRATEGIES = {
    "auto",
    "none",
    "hyde",
    "fusion",
    "step_back",
}


# ============================================================
# LLM PROVIDERS
# ============================================================

async def _call_ollama(
    prompt: str,
    system: str = "",
    max_tokens: int = 300,
) -> str:

    base_url = config.ollama.base_url.rstrip("/")

    try:
        async with httpx.AsyncClient(
            timeout=config.ollama.timeout
        ) as client:

            response = await client.post(
                f"{base_url}/api/generate",
                json={
                    "model": config.ollama.model,
                    "prompt": prompt,
                    "system": system or (
                        "You are a legal research assistant "
                        "specializing in Egyptian cybercrime law. "
                        "Follow the requested output format."
                    ),
                    "stream": False,
                    "options": {
                        "temperature": config.ollama.temperature,
                        "num_predict": max_tokens,
                    },
                },
            )

            response.raise_for_status()

            data = response.json()

            return str(
                data.get("response") or ""
            ).strip()

    except Exception as exc:
        logger.warning(
            "Ollama query transformation failed: %s",
            exc,
        )
        return ""


async def _call_groq(
    prompt: str,
    system: str = "",
    max_tokens: int = 300,
) -> str:

    try:
        from services.common.llm_client import llm_request

        full_prompt = (
            f"{system}\n\n{prompt}"
            if system
            else prompt
        )

        result = await llm_request(
            prompt=full_prompt,
            max_tokens=max_tokens,
            temperature=0.3,
        )

        return (
            result.strip()
            if isinstance(result, str)
            else ""
        )

    except Exception as exc:
        logger.warning(
            "Groq query transformation failed: %s",
            exc,
        )
        return ""


async def _call_llm(
    prompt: str,
    system: str = "",
    max_tokens: int = 300,
) -> str:

    provider = config.query_transform.llm_provider

    if provider == "ollama":

        result = await _call_ollama(
            prompt,
            system,
            max_tokens,
        )

        if result:
            return result

        logger.info(
            "Ollama unavailable. Trying Groq fallback."
        )

    if provider in ("groq", "ollama"):

        result = await _call_groq(
            prompt,
            system,
            max_tokens,
        )

        if result:
            return result

    logger.warning(
        "All LLM providers failed for query transformation."
    )

    # Important:
    # Never return the system prompt as a search query.
    return ""


# ============================================================
# HyDE TRANSFORMATION
# ============================================================

async def hyde_transform(query: str) -> str:

    if not config.query_transform.hyde_enabled:
        return query

    prompt = f"""
You are generating a hypothetical legal passage
for semantic retrieval.

Write a short hypothetical passage in Arabic that
is semantically relevant to the user's question
about Egyptian cybercrime law.

Rules:
- Use relevant Egyptian legal terminology.
- Do not invent article numbers.
- Do not invent law numbers.
- Do not invent specific penalties.
- Do not invent citations.
- Do not present the passage as verified legal advice.
- Return only the hypothetical passage in Arabic.

User query:
{query}

Hypothetical passage:
"""

    result = await _call_llm(
        prompt,
        max_tokens=200,
    )

    logger.debug(
        "HyDE generated %d characters",
        len(result),
    )

    return result


# ============================================================
# RAG-FUSION QUERY GENERATION
# ============================================================

async def rag_fusion_transform(
    query: str,
) -> List[str]:

    if not config.query_transform.rag_fusion_enabled:
        return [query]

    n = max(
        0,
        int(config.query_transform.rag_fusion_queries),
    )

    if n == 0:
        return [query]

    prompt = f"""
Generate {n} distinct Arabic search queries that seek
exactly the same legal information as the original query.

Rules:
- Use different legal terminology and phrasing.
- Preserve the original legal meaning.
- Preserve explicit law numbers and article numbers.
- Preserve dates and legal constraints.
- Do not invent legal claims.
- Return ONLY the queries.
- Return one query per line.
- Number them using 1., 2., etc.

Original query:
{query}

Variations:
"""

    response = await _call_llm(
        prompt,
        max_tokens=max(300, n * 65),
    )

    variations = []

    seen = {
        query.strip().casefold()
    }

    for line in response.splitlines():

        cleaned = re.sub(
            r"^\s*\d+[.)]\s*",
            "",
            line,
        ).strip()

        if not cleaned:
            continue

        normalized = cleaned.casefold()

        if normalized in seen:
            continue

        seen.add(normalized)

        variations.append(cleaned)

        if len(variations) >= n:
            break

    all_queries = [query] + variations

    logger.debug(
        "RAG-Fusion generated %d total queries",
        len(all_queries),
    )

    return all_queries


# ============================================================
# STEP-BACK TRANSFORMATION
# ============================================================

async def step_back_transform(
    query: str,
) -> str:

    if not config.query_transform.step_back_enabled:
        return query

    prompt = f"""
Given the following legal question, generate
one broader question about the same underlying
Egyptian legal concept.

Rules:
- Preserve the original legal subject.
- Preserve the Egyptian legal jurisdiction.
- Do not invent laws or citations.
- Return ONLY the broader question.
- Write the question in Arabic.

Specific question:
{query}

Broader question:
"""

    result = await _call_llm(
        prompt,
        max_tokens=150,
    )

    logger.debug(
        "Step-back generated %d characters",
        len(result),
    )

    return result


# ============================================================
# MAIN QUERY TRANSFORMATION
# ============================================================

async def transform_query(
    query: str,
    strategy: str = "auto",
) -> Dict[str, Any]:

    """
    Transform a user query using the selected strategy.

    Returns:
        original_query
        strategy
        queries
        vector_queries
        keyword_queries

    Additional metadata may include:
        hyde_document
        step_back_query
        fallback_reason
        error

    Notes:
        queries is retained for backward compatibility.

        vector_queries should be used for dense retrieval.

        keyword_queries should be used for keyword/BM25
        retrieval.
    """

    # --------------------------------------------------------
    # 1. Input Validation
    # --------------------------------------------------------

    if not isinstance(query, str) or not query.strip():

        raise ValueError(
            "Query must be a non-empty string."
        )

    query = query.strip()

    if strategy not in VALID_STRATEGIES:

        raise ValueError(
            f"Unsupported query transformation strategy: "
            f"{strategy}"
        )

    # --------------------------------------------------------
    # 2. Automatic Strategy Selection
    # --------------------------------------------------------

    if strategy == "auto":

        word_count = len(query.split())

        if (
            word_count <= 5
            and config.query_transform.hyde_enabled
        ):

            strategy = "hyde"

        elif (
            ("?" in query or "؟" in query)
            and word_count > 15
            and config.query_transform.step_back_enabled
        ):

            strategy = "step_back"

        elif config.query_transform.rag_fusion_enabled:

            strategy = "fusion"

        else:

            strategy = "none"

    # --------------------------------------------------------
    # 3. Default Result
    # --------------------------------------------------------

    result = {
        "original_query": query,
        "strategy": strategy,
        "queries": [query],
        "vector_queries": [query],
        "keyword_queries": [query],
    }

    # --------------------------------------------------------
    # 4. Apply Transformation
    # --------------------------------------------------------

    try:

        # ----------------------------------------------------
        # NONE
        # ----------------------------------------------------

        if strategy == "none":

            return result

        # ----------------------------------------------------
        # HyDE
        # ----------------------------------------------------

        elif strategy == "hyde":

            if not config.query_transform.hyde_enabled:

                result["strategy"] = "none"

                result["fallback_reason"] = (
                    "hyde_disabled"
                )

                return result

            transformed = await hyde_transform(query)

            if not transformed.strip():

                result["strategy"] = "none"

                result["fallback_reason"] = (
                    "hyde_generation_failed"
                )

                return result

            result["hyde_document"] = transformed

            # Backward-compatible output
            result["queries"] = [transformed]

            # Dense retrieval uses hypothetical passage
            result["vector_queries"] = [transformed]

            # Keyword retrieval uses original query
            result["keyword_queries"] = [query]

        # ----------------------------------------------------
        # RAG-FUSION
        # ----------------------------------------------------

        elif strategy == "fusion":

            if not config.query_transform.rag_fusion_enabled:

                result["strategy"] = "none"

                result["fallback_reason"] = (
                    "fusion_disabled"
                )

                return result

            variations = await rag_fusion_transform(query)

            if len(variations) <= 1:

                result["strategy"] = "none"

                result["fallback_reason"] = (
                    "fusion_generation_failed"
                )

                return result

            result["queries"] = variations

            result["vector_queries"] = variations

            result["keyword_queries"] = variations

        # ----------------------------------------------------
        # STEP-BACK
        # ----------------------------------------------------

        elif strategy == "step_back":

            if not config.query_transform.step_back_enabled:

                result["strategy"] = "none"

                result["fallback_reason"] = (
                    "step_back_disabled"
                )

                return result

            broader = await step_back_transform(query)

            if (
                not broader.strip()
                or broader.strip() == query
            ):

                result["strategy"] = "none"

                result["fallback_reason"] = (
                    "step_back_generation_failed"
                )

                return result

            result["step_back_query"] = broader

            result["queries"] = [
                query,
                broader,
            ]

            result["vector_queries"] = [
                query,
                broader,
            ]

            result["keyword_queries"] = [
                query,
                broader,
            ]

    # --------------------------------------------------------
    # 5. Exception Handling
    # --------------------------------------------------------

    except Exception as exc:

        logger.exception(
            "Query transformation failed"
        )

        result = {
            "original_query": query,
            "strategy": "none",
            "queries": [query],
            "vector_queries": [query],
            "keyword_queries": [query],
            "fallback_reason": "transformation_exception",
            "error": str(exc),
        }

    return result