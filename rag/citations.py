"""
Citation Validation

Verify that retrieved legal articles exist in ChromaDB
and match the expected law and crime type.

This validates database existence and metadata consistency.
It does NOT verify legal correctness or whether an article
supports a generated answer.
"""

import logging
import re
import unicodedata

from typing import List, Dict, Any, Optional

from .config import config


logger = logging.getLogger("rag.citations")


# ============================================================
# 1. CHROMADB CLIENT
# ============================================================

def _get_chroma_client():
    """
    Reuse the cached ChromaDB client from retriever.py.
    """
    from .retriever import _get_chroma

    return _get_chroma()


# ============================================================
# 2. COLLECTION RESOLUTION
# ============================================================

def _get_collection_name(tenant_id: str) -> str:
    """
    Resolve the collection name using the same convention
    as hybrid_retrieve().
    """

    collection_name = config.chroma.collection_name

    if config.multi_tenant.enabled and tenant_id != "default":
        collection_name = (
            f"{config.multi_tenant.namespace_prefix}{tenant_id}"
        )

    return collection_name


# ============================================================
# 3. TEXT NORMALIZATION
# ============================================================

def _normalize_text(value: Any) -> str:
    """
    Normalize Arabic/English metadata values for comparison.

    Examples:
        "الإبتزاز الإلكتروني" -> "الابتزاز الالكتروني"
        "  Cyber   Crime "    -> "cyber crime"
    """

    if value is None:
        return ""

    text = str(value).strip().lower()

    # Normalize Unicode representation
    text = unicodedata.normalize("NFKC", text)

    # Remove Arabic diacritics and tatweel
    text = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", text)

    # Normalize Arabic letters
    translation_table = str.maketrans({
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ى": "ي",
        "ة": "ه",
    })

    text = text.translate(translation_table)

    # Normalize whitespace
    text = " ".join(text.split())

    return text


def _values_match(
    expected: Any,
    actual: Any
) -> bool:
    """
    Compare two metadata values after normalization.
    """

    expected_normalized = _normalize_text(expected)
    actual_normalized = _normalize_text(actual)

    return (
        bool(expected_normalized)
        and bool(actual_normalized)
        and expected_normalized == actual_normalized
    )


# ============================================================
# 4. VALIDATION RESPONSE
# ============================================================

def _build_response(
    articles: List[Dict[str, Any]],
    valid: List[Dict[str, Any]],
    invalid: List[Dict[str, Any]],
    found_count: int,
    missing_count: int,
    mismatch_count: int,
    error_count: int = 0,
) -> Dict[str, Any]:
    """
    Build a consistent validation response.
    """

    status = (
        "PASSED"
        if articles and len(valid) == len(articles)
        else "FAILED"
    )

    return {
        "valid": valid,
        "invalid": invalid,
        "status": status,
        "validation_details": {
            "total_checked": len(articles),
            "found": found_count,
            "missing": missing_count,
            "crime_type_mismatch": mismatch_count,
            "validation_errors": error_count,
        },
    }


# ============================================================
# 5. MAIN CITATION VALIDATION
# ============================================================

def validate_citations(
    articles: List[Dict[str, Any]],
    crime_type: str,
    tenant_id: str = "default",
) -> Dict[str, Any]:
    """
    Validate retrieved legal articles against ChromaDB.

    Validation rules:
        1. Article number must be present.
        2. Article number must exist in ChromaDB.
        3. Law must match when provided.
        4. Crime type must match when requested.
        5. All matching chunks are examined.
        6. A matching chunk must satisfy all required conditions.

    Args:
        articles:
            Retrieved articles containing:
                - article_number
                - law
                - text (optional)

        crime_type:
            Expected crime category.
            Empty string disables crime-type validation.

        tenant_id:
            Tenant namespace.

    Returns:
        {
            "valid": [...],
            "invalid": [...],
            "status": "PASSED" | "FAILED",
            "validation_details": {...}
        }
    """

    valid = []
    invalid = []

    found_count = 0
    missing_count = 0
    mismatch_count = 0
    error_count = 0

    # --------------------------------------------------------
    # STEP 1: EMPTY INPUT
    # --------------------------------------------------------

    if not articles:
        logger.warning(
            "Citation validation skipped: no articles provided"
        )

        return _build_response(
            articles=articles,
            valid=valid,
            invalid=invalid,
            found_count=0,
            missing_count=0,
            mismatch_count=0,
        )

    # --------------------------------------------------------
    # STEP 2: CONNECT TO CHROMADB
    # --------------------------------------------------------

    try:
        client = _get_chroma_client()

        collection_name = _get_collection_name(tenant_id)

        # Do not create a collection during validation.
        collection = client.get_collection(
            name=collection_name
        )

    except Exception as exc:

        logger.exception(
            "Failed to access ChromaDB collection during "
            "citation validation"
        )

        return _build_response(
            articles=articles,
            valid=[],
            invalid=[
                {
                    "article": article,
                    "reason": (
                        f"ChromaDB connection/collection error: {exc}"
                    ),
                }
                for article in articles
            ],
            found_count=0,
            missing_count=0,
            mismatch_count=0,
            error_count=len(articles),
        )

    # --------------------------------------------------------
    # STEP 3: VALIDATE EACH ARTICLE
    # --------------------------------------------------------

    for article in articles:

        article_number = article.get("article_number")
        expected_law = article.get("law", "")

        # ----------------------------------------------------
        # STEP 3.1: CHECK ARTICLE NUMBER
        # ----------------------------------------------------

        if article_number is None or not str(article_number).strip():

            invalid.append({
                "article": article,
                "reason": "Missing article_number",
            })

            missing_count += 1

            logger.warning(
                "Citation validation failed: missing article_number"
            )

            continue

        article_number = str(article_number).strip()

        # ----------------------------------------------------
        # STEP 3.2: QUERY CHROMADB
        # ----------------------------------------------------

        try:

            result = collection.get(
                where={
                    "article_number": article_number
                },
                include=["metadatas"],
            )

            # ChromaDB returns IDs even when not included explicitly.
            ids = result.get("ids") or []
            metadatas = result.get("metadatas") or []

            # ------------------------------------------------
            # STEP 3.3: CHECK ARTICLE EXISTENCE
            # ------------------------------------------------

            if not ids:

                invalid.append({
                    "article": article,
                    "reason": (
                        f"Article {article_number} "
                        "not found in ChromaDB"
                    ),
                })

                missing_count += 1

                logger.warning(
                    "Article %s not found in ChromaDB",
                    article_number,
                )

                continue

            # Article number exists.
            found_count += 1

            # ------------------------------------------------
            # STEP 3.4: CHECK ALL MATCHING CHUNKS
            # ------------------------------------------------

            law_matched = False
            crime_type_matched = False
            fully_matched = False

            observed_laws = set()
            observed_crime_types = set()

            for metadata in metadatas:

                if not isinstance(metadata, dict):
                    continue

                stored_law = metadata.get("law", "")

                stored_crime_type = (
                    metadata.get("crime_type")
                    or metadata.get("category")
                    or ""
                )

                if stored_law:
                    observed_laws.add(str(stored_law))

                if stored_crime_type:
                    observed_crime_types.add(
                        str(stored_crime_type)
                    )

                # --------------------------------------------
                # LAW VALIDATION
                # --------------------------------------------

                if expected_law:
                    current_law_match = _values_match(
                        expected_law,
                        stored_law,
                    )
                else:
                    # No expected law supplied.
                    current_law_match = True

                # --------------------------------------------
                # CRIME TYPE VALIDATION
                # --------------------------------------------

                if crime_type:
                    current_crime_match = _values_match(
                        crime_type,
                        stored_crime_type,
                    )
                else:
                    # Crime type validation not requested.
                    current_crime_match = True

                if current_law_match:
                    law_matched = True

                if current_crime_match:
                    crime_type_matched = True

                # Both conditions must match on the SAME chunk.
                if current_law_match and current_crime_match:

                    fully_matched = True
                    break

            # ------------------------------------------------
            # STEP 3.5: VALID ARTICLE
            # ------------------------------------------------

            if fully_matched:

                valid.append(article)

                logger.debug(
                    "Citation validated: article=%s law=%s crime_type=%s",
                    article_number,
                    expected_law,
                    crime_type,
                )

                continue

            # ------------------------------------------------
            # STEP 3.6: INVALID ARTICLE
            # ------------------------------------------------

            if expected_law and not law_matched:

                reason = (
                    f"Law mismatch for article {article_number}. "
                    f"Expected: {expected_law}. "
                    f"Found: {sorted(observed_laws)}"
                )

            elif crime_type and not crime_type_matched:

                reason = (
                    f"Crime type mismatch for article "
                    f"{article_number}. "
                    f"Expected: {crime_type}. "
                    f"Found: {sorted(observed_crime_types)}"
                )

                mismatch_count += 1

            else:

                reason = (
                    f"Article {article_number} exists, "
                    "but no single chunk matches all "
                    "required metadata conditions"
                )

                if crime_type:
                    mismatch_count += 1

            invalid.append({
                "article": article,
                "reason": reason,
            })

            logger.warning(
                "Citation validation failed: %s",
                reason,
            )

        # ----------------------------------------------------
        # STEP 3.7: HANDLE QUERY ERRORS
        # ----------------------------------------------------

        except Exception as exc:

            logger.exception(
                "Error validating article %s",
                article_number,
            )

            invalid.append({
                "article": article,
                "reason": (
                    f"Validation error: {exc}"
                ),
            })

            error_count += 1

    # --------------------------------------------------------
    # STEP 4: BUILD FINAL RESPONSE
    # --------------------------------------------------------

    response = _build_response(
        articles=articles,
        valid=valid,
        invalid=invalid,
        found_count=found_count,
        missing_count=missing_count,
        mismatch_count=mismatch_count,
        error_count=error_count,
    )

    logger.info(
        "Citation validation completed | "
        "tenant=%s | total=%s | valid=%s | "
        "invalid=%s | status=%s",
        tenant_id,
        len(articles),
        len(valid),
        len(invalid),
        response["status"],
    )

    return response