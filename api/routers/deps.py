"""Shared dependencies and helpers imported by every domain router.

Keep this file small — only objects that multiple routers need live here.
"""
import os
import json
import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
from fastapi import Request, HTTPException, status
from slowapi import Limiter
from slowapi.util import get_remote_address

from services.auth.auth import decode_token, TokenResponse, UserResponse
from services.auth.middleware import get_current_user, get_current_user_id
from services.database.database import (
    log_audit_event,
    get_supabase,
)
from .resilience import retry_with_backoff, get_retry_config_for_service, ServiceCallError  # type: ignore[attr-defined]

logger = logging.getLogger("api.gateway")

# ── Rate limiter (Redis-backed in prod, in-memory in dev) ─────────────────────
_redis_url = os.getenv("REDIS_URL", "")
limiter = Limiter(
    key_func=lambda request: _rate_limit_key(request),
    storage_uri=_redis_url if _redis_url else "memory://",
)


def _rate_limit_key(request: Request) -> str:
    token = request.headers.get("Authorization", "")
    if token.lower().startswith("bearer "):
        try:
            payload = decode_token(token.split(" ", 1)[1])
            if payload.get("sub"):
                return f"user:{payload.get('sub')}"
        except Exception:
            pass
    return get_remote_address(request)


# ── Service URLs ──────────────────────────────────────────────────────────────
_SELF = os.getenv("MONOLITH_BASE_URL", "http://localhost:8000")
SERVICE_URLS: Dict[str, str] = {
    "ocr":          os.getenv("OCR_SERVICE_URL",          f"{_SELF}/ocr"),
    "classifier":   os.getenv("CLASSIFIER_SERVICE_URL",   f"{_SELF}/classifier"),
    "rag":          os.getenv("RAG_SERVICE_URL",           f"{_SELF}/rag"),
    "verification": os.getenv("VERIFICATION_SERVICE_URL", f"{_SELF}/verification"),
    "pdf":          os.getenv("PDF_SERVICE_URL",           f"{_SELF}/pdf"),
    "chatbot":      os.getenv("CHATBOT_SERVICE_URL",       f"{_SELF}/chat"),
}


# ── Microservice proxy ────────────────────────────────────────────────────────
async def call_microservice(
    service_name: str,
    method: str,
    url: str,
    params: Optional[dict] = None,
    json_payload: Optional[dict] = None,
    files: Optional[Any] = None,
    timeout: Optional[float] = None,
) -> httpx.Response:
    config = get_retry_config_for_service(service_name)
    timeout = timeout or config.get("timeout", 30.0)

    async def _request() -> httpx.Response:
        async with httpx.AsyncClient() as client:
            response = await client.request(
                method, url,
                params=params, json=json_payload, files=files, timeout=timeout,
            )
            response.raise_for_status()
            return response

    try:
        return await retry_with_backoff(
            _request,
            max_retries=config.get("max_retries", 2),
            initial_delay=config.get("initial_delay", 1.0),
            max_delay=config.get("max_delay", 30.0),
            exponential_base=config.get("exponential_base", 2.0),
            jitter=True,
        )
    except Exception as exc:
        raise ServiceCallError(service=service_name, error=str(exc)) from exc


# ── Audit helper ──────────────────────────────────────────────────────────────
def audit_action(
    user_id: Optional[str],
    action: str,
    resource_type: str = "",
    resource_id: str = "",
    metadata: Optional[dict] = None,
) -> None:
    """Fire-and-forget audit log. Safe to call from any context."""
    if not action:
        return
    coro = log_audit_event(
        action=action,
        user_id=user_id,
        resource_type=resource_type,
        resource_id=resource_id,
        metadata=metadata or {},
    )
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(coro)
    except RuntimeError:
        try:
            asyncio.run(coro)
        except Exception:
            logger.warning("Audit log failed (no event loop)", exc_info=True)
    except Exception:
        logger.warning("Audit log failed", exc_info=True)


# ── Case result normaliser ────────────────────────────────────────────────────
def normalize_case_result(result: Any) -> Optional[Dict[str, Any]]:
    """Return a dict payload for case results stored as JSON strings or dicts."""
    if isinstance(result, str):
        try:
            parsed = json.loads(result)
        except (json.JSONDecodeError, TypeError) as e:
            logger.error(f"Failed to parse case result: {e}")
            return {"_parse_error": str(e), "_raw": str(result)[:200]}
        return parsed if isinstance(parsed, dict) else None
    return result if isinstance(result, dict) else None


# ── Admin gate ────────────────────────────────────────────────────────────────
async def get_current_admin(
    current_user: UserResponse = None,  # replaced by Depends at call site
) -> UserResponse:
    """Raise 403 if the authenticated user is not an admin."""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return current_user
