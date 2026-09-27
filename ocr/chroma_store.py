from __future__ import annotations

import logging
import os
import threading
import time
from functools import lru_cache
from typing import Any, Dict, List, Optional

from models import OCRResponse

logger = logging.getLogger("ocr.chroma")

CHROMA_AVAILABLE = False
try:
    import chromadb
    from sentence_transformers import SentenceTransformer

    CHROMA_AVAILABLE = True
except ImportError:
    logger.warning("chromadb/sentence-transformers not installed \u2014 vector store disabled")

CHROMA_HOST = os.getenv("CHROMA_HOST", "localhost")
CHROMA_PORT = int(os.getenv("CHROMA_PORT", "8000"))
CHROMA_COLLECTION = os.getenv("CHROMA_COLLECTION", "evidence")
# Default to a local persistent store: an HTTP client pointed at the API
# gateway port would self-connect and deadlock the single-process event loop.
CHROMA_USE_PERSISTENT = os.getenv("CHROMA_PERSISTENT", "true").lower() == "true"
CHROMA_PERSIST_DIR = os.getenv(
    "CHROMA_PERSIST_DIR",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "chroma_data"),
)

_client = None
_collection = None
_embedder = None
_init_lock = threading.Lock()


def _ensure_connection() -> None:
    global _client, _collection, _embedder
    if _collection is not None:
        return
    if not CHROMA_AVAILABLE:
        return

    with _init_lock:
        if _collection is not None:
            return
        try:
            if CHROMA_USE_PERSISTENT:
                _client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
                logger.info("ChromaDB persistent client at %s", CHROMA_PERSIST_DIR)
            else:
                _client = chromadb.HttpClient(host=CHROMA_HOST, port=CHROMA_PORT)
                logger.info("ChromaDB HTTP client at %s:%s", CHROMA_HOST, CHROMA_PORT)

            _collection = _client.get_or_create_collection(CHROMA_COLLECTION)
            _embedder = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
            logger.info("ChromaDB connected \u2014 collection=%s", CHROMA_COLLECTION)
        except Exception as exc:
            logger.warning("ChromaDB %s failed (%s) \u2014 trying in-memory", "persistent" if CHROMA_USE_PERSISTENT else "HTTP", exc)
            try:
                _client = chromadb.EphemeralClient()
                _collection = _client.get_or_create_collection(CHROMA_COLLECTION)
                _embedder = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
                logger.info("ChromaDB in-memory fallback \u2014 collection=%s", CHROMA_COLLECTION)
            except Exception as exc2:
                logger.warning("ChromaDB unavailable (%s) \u2014 continuing without indexing", exc2)
                _client = None
                _collection = None


def is_available() -> bool:
    return _collection is not None


def store_ocr_result(
    ocr_response: OCRResponse,
    case_id: str = "",
    document_id: str = "",
    page_number: int = 1,
) -> bool:
    _ensure_connection()
    if _collection is None or _embedder is None:
        return False

    try:
        text = ocr_response.clean_text or ocr_response.raw_text
        if not text.strip():
            return False

        embedding = _embedder.encode(text).tolist()

        doc_id = f"{document_id or 'doc'}_p{page_number}"
        metadata = {
            "case_id": case_id or "",
            "document_id": document_id or "",
            "page_number": page_number,
            "language": ocr_response.document_language,
            "crime_type": ocr_response.crime_type,
            "confidence": ocr_response.confidence,
            "entities": str(ocr_response.entities.model_dump()),
            "timestamp": time.time(),
        }

        _collection.add(
            embeddings=[embedding],
            documents=[text],
            metadatas=[metadata],
            ids=[doc_id],
        )
        logger.info("ChromaDB stored: %s", doc_id)
        return True

    except Exception as exc:
        logger.warning("ChromaDB store failed (%s) \u2014 continuing without indexing", exc)
        return False


def store_ocr_results_batch(
    items: List[Dict[str, Any]],
) -> int:
    _ensure_connection()
    if _collection is None or _embedder is None:
        return 0

    success = 0
    for item in items:
        try:
            text = item.get("clean_text") or item.get("raw_text") or ""
            if not text.strip():
                continue

            embedding = _embedder.encode(text).tolist()
            doc_id = item.get("doc_id", f"doc_{time.time_ns()}")
            metadata = {
                "case_id": item.get("case_id", ""),
                "document_id": item.get("document_id", ""),
                "page_number": item.get("page_number", 1),
                "language": item.get("language", "unknown"),
                "crime_type": item.get("crime_type", ""),
                "confidence": item.get("confidence", 0.0),
                "timestamp": time.time(),
            }

            _collection.add(
                embeddings=[embedding],
                documents=[text],
                metadatas=[metadata],
                ids=[doc_id],
            )
            success += 1
        except Exception as exc:
            logger.warning("Batch store item failed: %s", exc)

    logger.info("ChromaDB batch stored %d/%d items", success, len(items))
    return success


@lru_cache(maxsize=64)
def _embed_query(query: str, _salt: str = "") -> List[float]:
    if _embedder is None:
        return []
    return _embedder.encode(query).tolist()


def search_similar(
    query: str,
    n_results: int = 5,
    filter_criteria: Optional[Dict[str, str]] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    _ensure_connection()
    if _collection is None or _embedder is None:
        return []

    try:
        if use_cache:
            query_embedding = _embed_query(query, _salt=str(n_results))
        else:
            query_embedding = _embedder.encode(query).tolist()

        if not query_embedding:
            return []

        results = _collection.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
            where=filter_criteria,
        )

        items = []
        for i in range(len(results["ids"][0])):
            items.append({
                "id": results["ids"][0][i],
                "document": results["documents"][0][i],
                "metadata": results["metadatas"][0][i],
                "distance": results["distances"][0][i] if results.get("distances") else None,
            })
        return items

    except Exception as exc:
        logger.warning("ChromaDB search failed: %s", exc)
        return []


def delete_document(doc_id: str) -> bool:
    _ensure_connection()
    if _collection is None:
        return False
    try:
        _collection.delete(ids=[doc_id])
        return True
    except Exception as exc:
        logger.warning("ChromaDB delete failed: %s", exc)
        return False


def clear_query_cache() -> None:
    _embed_query.cache_clear()
    logger.info("ChromaDB query cache cleared")


def health_check() -> Dict[str, Any]:
    _ensure_connection()
    if _collection is None:
        return {"connected": False, "available": CHROMA_AVAILABLE}
    try:
        count = _collection.count()
        return {
            "connected": True,
            "available": CHROMA_AVAILABLE,
            "collection": CHROMA_COLLECTION,
            "document_count": count,
        }
    except Exception as exc:
        return {"connected": False, "available": CHROMA_AVAILABLE, "error": str(exc)}
