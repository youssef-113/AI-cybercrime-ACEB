"""Authentication and Session Management routes."""
import uuid
import logging
from datetime import datetime
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from services.auth.auth import (
    RegisterRequest, LoginRequest, TokenResponse, RefreshRequest,
    ChangePasswordRequest, UserResponse, decode_token,
)
from services.auth.middleware import get_current_user, get_current_user_id
from services.database.database import (
    register_user, login_user, refresh_access_token, logout_user,
    change_user_password, get_supabase,
    create_chat_session, get_user_sessions,
    get_case_by_id,
)
from .deps import audit_action, limiter, get_current_admin

logger = logging.getLogger("api.auth")

router = APIRouter(tags=["auth"])


# ── Auth Routes ───────────────────────────────────────────────────────────────

@router.post("/auth/register", response_model=TokenResponse, status_code=201)
@limiter.limit("5/minute")
async def register(request: Request, req: RegisterRequest):
    """Register a new user account."""
    response = await register_user(req)
    audit_action(
        user_id=response.user.id,
        action="user.register",
        resource_type="user",
        resource_id=response.user.id,
        metadata={"email": response.user.email},
    )
    return response


@router.post("/auth/login", response_model=TokenResponse)
@limiter.limit("10/minute")
async def login(request: Request, req: LoginRequest):
    """Login with email and password."""
    response = await login_user(req)
    audit_action(
        user_id=response.user.id,
        action="user.login",
        resource_type="user",
        resource_id=response.user.id,
        metadata={"email": response.user.email},
    )
    return response


@router.post("/auth/refresh")
@limiter.limit("10/minute")
async def refresh_token(request: Request, req: RefreshRequest):
    """Exchange a refresh token for new access + refresh tokens."""
    payload = decode_token(req.refresh_token)
    user_id = payload.get("sub")
    response = await refresh_access_token(req)
    audit_action(
        user_id=user_id,
        action="user.refresh",
        resource_type="user",
        resource_id=user_id or "",
        metadata={"token_type": "refresh"},
    )
    return response


@router.post("/auth/logout")
async def logout(user_id: str = Depends(get_current_user_id)):
    """Logout — revokes all refresh tokens."""
    await logout_user(user_id)
    audit_action(user_id=user_id, action="user.logout", resource_type="user", resource_id=user_id)
    return {"message": "Logged out successfully"}


@router.get("/auth/me", response_model=UserResponse)
async def get_me(current_user: UserResponse = Depends(get_current_user)):
    """Get the current authenticated user's profile."""
    return current_user


@router.put("/auth/password")
async def change_password(
    req: ChangePasswordRequest,
    user_id: str = Depends(get_current_user_id),
):
    """Change the current user's password (requires current_password verification)."""
    await change_user_password(user_id, req)
    return {"message": "Password changed successfully. Please login again."}


@router.get("/auth/users")
async def list_users(current_admin: UserResponse = Depends(get_current_admin)):
    """List all users — admin only. Returns safe subset of fields (no password_hash)."""
    db = get_supabase()
    result = db.table("users").select(
        "id, email, full_name, role, is_active, is_verified, created_at, last_login_at"
    ).order("created_at", desc=True).execute()
    return {"users": result.data or []}


@router.post("/auth/verify")
async def verify_session(current_user: UserResponse = Depends(get_current_user)):
    """Verify current session is valid. Returns tenant_id and active session."""
    tenant_id = f"user_{current_user.id}"
    sessions = await get_user_sessions(current_user.id)
    active_session = next((s for s in sessions if s.get("is_active")), None)
    if not active_session:
        session_id = str(uuid.uuid4())
        session_data = await create_chat_session(current_user.id, session_id)
        active_session = session_data or {"session_id": session_id}
    return {
        "valid": True,
        "user": current_user,
        "tenant_id": tenant_id,
        "session_id": active_session.get("session_id", ""),
        "message": "Session is valid",
    }


# ── Session Routes ────────────────────────────────────────────────────────────

class CreateSessionRequest(BaseModel):
    case_id: Optional[str] = None
    linked_case_id: Optional[str] = None
    title: Optional[str] = None
    context: Optional[dict] = None
    language: str = "ar"
    model_used: Optional[str] = None
    temperature: float = 0.3
    max_tokens: int = 800


@router.post("/sessions")
async def create_session(
    request: CreateSessionRequest,
    user_id: str = Depends(get_current_user_id),
):
    """Create a new chat session for the user."""
    session_id = str(uuid.uuid4())
    session_data = await create_chat_session(
        user_id=user_id,
        session_id=session_id,
        case_context=request.context,
    )
    if not session_data:
        raise HTTPException(status_code=500, detail="Failed to create session")
    return {
        "session_id": session_data.get("session_id") or session_id,
        "user_id": session_data.get("user_id") or user_id,
        "is_active": session_data.get("is_active", True),
        "created_at": session_data.get("created_at", datetime.utcnow().isoformat()),
        "case_id": session_data.get("case_id") or request.case_id,
    }


@router.get("/sessions")
async def list_user_sessions(
    user_id: str = Depends(get_current_user_id),
    limit: int = 10,
    offset: int = 0,
):
    """List the current user's chat sessions (paginated).
    The user is always inferred from the JWT — no user_id path param needed.
    """
    db = get_supabase()
    count_result = (
        db.table("chat_sessions")
        .select("*", count="exact")
        .eq("user_id", user_id)
        .execute()
    )
    total = count_result.count or 0
    result = (
        db.table("chat_sessions")
        .select("*")
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .range(offset, offset + limit - 1)
        .execute()
    )
    sessions = [
        {
            "session_id": s["session_id"],
            "user_id": s["user_id"],
            "is_active": s["is_active"],
            "created_at": s["created_at"],
            "case_id": s.get("case_id"),
        }
        for s in result.data
    ]
    return {"sessions": sessions, "total": total, "limit": limit, "offset": offset}


@router.get("/sessions/{session_id}")
async def get_session_details(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
):
    """Get session details (verifies ownership)."""
    db = get_supabase()
    result = (
        db.table("chat_sessions")
        .select("*")
        .eq("session_id", session_id)
        .eq("user_id", user_id)
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="Session not found")
    session = result.data[0]
    messages_result = (
        db.table("chat_messages")
        .select("*", count="exact")
        .eq("session_id", session_id)
        .execute()
    )
    return {
        "session_id": session["session_id"],
        "user_id": session["user_id"],
        "is_active": session["is_active"],
        "created_at": session["created_at"],
        "updated_at": session.get("updated_at"),
        "case_id": session.get("case_id"),
        "message_count": messages_result.count or 0,
        "tenant_id": f"user_{user_id}",
    }
