"""Admin-only routes: user management, stats, case oversight, security events."""
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, validator

from services.auth.auth import UserResponse
from services.auth.middleware import get_current_user
from services.database.database import get_supabase
from .deps import get_current_admin

logger = logging.getLogger("api.admin")

router = APIRouter(tags=["admin"])

# Safe columns for user queries — never expose password_hash
_USER_SAFE_COLS = "id, email, full_name, role, is_active, is_verified, created_at, last_login_at"
_USER_DETAIL_COLS = "id, email, full_name, role, is_active, is_verified, phone, created_at, last_login_at"


@router.get("/admin/users")
async def admin_list_users(
    limit: int = 50,
    offset: int = 0,
    role: Optional[str] = None,
    is_active: Optional[bool] = None,
    current_admin: UserResponse = Depends(get_current_admin),
):
    """List all users with filtering. Never returns password_hash."""
    db = get_supabase()
    query = db.table("users").select(_USER_SAFE_COLS)
    if role:
        query = query.eq("role", role)
    if is_active is not None:
        query = query.eq("is_active", is_active)
    result = query.range(offset, offset + limit - 1).order("created_at", desc=True).execute()
    return {"users": result.data or [], "total": len(result.data or []), "limit": limit, "offset": offset}


@router.get("/admin/users/{user_id}")
async def admin_get_user(
    user_id: str,
    current_admin: UserResponse = Depends(get_current_admin),
):
    """Get detailed user information. Never returns password_hash."""
    db = get_supabase()
    result = db.table("users").select(_USER_DETAIL_COLS).eq("id", user_id).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="User not found")
    return result.data[0]


class AdminUpdateUserRequest(BaseModel):
    """Allowed fields for admin user update. Prevents mass assignment."""
    full_name: Optional[str] = None
    is_active: Optional[bool] = None
    is_verified: Optional[bool] = None
    role: Optional[str] = None

    @validator("role")
    def validate_role(cls, v):
        if v is not None and v not in ("user", "admin"):
            raise ValueError("role must be 'user' or 'admin'")
        return v


@router.put("/admin/users/{user_id}")
async def admin_update_user(
    user_id: str,
    update_data: AdminUpdateUserRequest,
    current_admin: UserResponse = Depends(get_current_admin),
):
    """Update user fields (admin only). Only explicitly supplied fields are changed."""
    db = get_supabase()
    updates = {k: v for k, v in update_data.dict(exclude_none=True).items()}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    result = db.table("users").update(updates).eq("id", user_id).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="User not found")
    return result.data[0]


@router.delete("/admin/users/{user_id}")
async def admin_delete_user(
    user_id: str,
    current_admin: UserResponse = Depends(get_current_admin),
):
    """Soft-delete user (sets is_active=False). Cannot deactivate admin accounts."""
    db = get_supabase()
    user_result = db.table("users").select("role").eq("id", user_id).execute()
    if not user_result.data:
        raise HTTPException(status_code=404, detail="User not found")
    if user_result.data[0].get("role") == "admin":
        raise HTTPException(status_code=403, detail="Cannot delete admin accounts")
    db.table("users").update(
        {"is_active": False, "deleted_at": datetime.now(timezone.utc).isoformat()}
    ).eq("id", user_id).execute()
    return {"message": "User deactivated successfully"}


@router.get("/admin/stats")
async def admin_get_stats(
    current_admin: UserResponse = Depends(get_current_admin),
):
    """System statistics via COUNT aggregates — O(1) regardless of table size."""
    db = get_supabase()

    def _count(table: str, **filters) -> int:
        q = db.table(table).select("*", count="exact")
        for col, val in filters.items():
            q = q.eq(col, val)
        return q.limit(1).execute().count or 0

    return {
        "users": {
            "total":    _count("users"),
            "active":   _count("users", is_active=True),
            "inactive": _count("users", is_active=False),
            "admins":   _count("users", role="admin"),
        },
        "cases": {
            "total":      _count("cases"),
            "processing": _count("cases", status="processing"),
            "completed":  _count("cases", status="completed"),
            "failed":     _count("cases", status="failed"),
        },
        "verifications": {
            "total":    _count("verification_cases"),
            "approved": _count("verification_cases", final_status="APPROVED"),
            "rejected": _count("verification_cases", final_status="REJECTED"),
            "pending":  _count("verification_cases", final_status="PENDING"),
        },
    }


@router.get("/admin/cases")
async def admin_list_cases(
    limit: int = 50,
    offset: int = 0,
    status: Optional[str] = None,
    current_admin: UserResponse = Depends(get_current_admin),
):
    """List all cases with optional status filter."""
    db = get_supabase()
    query = db.table("cases").select("*")
    if status:
        query = query.eq("status", status)
    result = query.range(offset, offset + limit - 1).order("created_at", desc=True).execute()
    return {"cases": result.data or [], "total": len(result.data or []), "limit": limit, "offset": offset}


@router.get("/admin/security-events")
async def admin_list_security_events(
    limit: int = 50,
    offset: int = 0,
    severity: Optional[str] = None,
    current_admin: UserResponse = Depends(get_current_admin),
):
    """List security events (admin only)."""
    db = get_supabase()
    query = db.table("security_events").select("*")
    if severity:
        query = query.eq("severity", severity)
    result = query.range(offset, offset + limit - 1).order("created_at", desc=True).execute()
    return {"events": result.data or [], "total": len(result.data or []), "limit": limit, "offset": offset}


@router.post("/admin/security-events/{event_id}/resolve")
async def admin_resolve_security_event(
    event_id: str,
    current_admin: UserResponse = Depends(get_current_admin),
):
    """Mark a security event as resolved."""
    db = get_supabase()
    result = db.table("security_events").update({"resolved": True}).eq("id", event_id).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="Security event not found")
    return {"message": "Security event resolved"}
