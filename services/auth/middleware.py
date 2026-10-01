"""Explicit re-exports from auth.middleware for the services.auth namespace.

Same motivation as services/auth/auth.py — replaces the wildcard shim with
named re-exports so static analysis tools can resolve every symbol.
"""
from auth.middleware import (  # noqa: F401
    # ── FastAPI dependency functions ─────────────────────────────────────────
    get_current_user,
    get_current_user_id,
    get_optional_user,
    get_session_tenant,
    require_session,
)
