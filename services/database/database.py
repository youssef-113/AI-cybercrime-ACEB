"""Database Access Layer for Cybercrime System (Supabase PostgreSQL with local fallback)."""
import os
import json
import uuid
import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

from fastapi import HTTPException, status
from auth.auth import (
    RegisterRequest, LoginRequest, TokenResponse, RefreshRequest,
    ChangePasswordRequest, UserResponse, create_access_token,
    create_refresh_token, decode_token, hash_password, verify_password
)

logger = logging.getLogger("services.database")

_supabase_client = None

# In-memory storage fallback for local development or when Supabase is disconnected
_IN_MEMORY_DB: Dict[str, Dict[str, Any]] = {
    "users": {},
    "cases": {},
    "chat_sessions": {},
    "chat_messages": {},
    "session_uploads": {},
    "audit_logs": {},
}


class DummyQueryBuilder:
    """Fallback QueryBuilder that mimics the Supabase Python client interface.

    Rules / gotchas:
    - Chaining order matters in the real Supabase client:
        table.select().eq(...).execute()    # SELECT then filter — ✅ correct
        table.update(data).eq(id).execute() # UPDATE then filter — ✅ correct
    - This class is order-independent: filters always narrow ``self.data``
      regardless of when they are applied.  That matches real Supabase behaviour
      because the ORM builds a query object before executing.
    - ``select(..., count="exact")`` stores the pre-slice count so
      ``.limit(1).execute().count`` returns the true cardinality.
    """

    def __init__(self, table_name: str):
        self.table_name = table_name
        self._all_data: List[dict] = list(_IN_MEMORY_DB.get(table_name, {}).values())
        self.data: List[dict] = list(self._all_data)   # mutable working set
        self.count_val: int = len(self.data)
        self._pending_update: Optional[dict] = None    # deferred until execute()

    # ── DML ──────────────────────────────────────────────────────────────────

    def select(self, *args, **kwargs) -> "DummyQueryBuilder":
        """Mirror select(); count= kwarg is handled at execute() time."""
        self._count_requested = "count" in kwargs
        return self

    def insert(self, data: Any, *args, **kwargs) -> "DummyQueryBuilder":
        records = data if isinstance(data, list) else [data]
        for r in records:
            r_id = r.get("id") or r.get("case_id") or r.get("session_id") or str(uuid.uuid4())
            _IN_MEMORY_DB[self.table_name][r_id] = r
        self.data = records
        return self

    def update(self, data: dict, *args, **kwargs) -> "DummyQueryBuilder":
        """Defer the update payload; apply it to filtered rows at execute()."""
        self._pending_update = data
        return self

    def delete(self, *args, **kwargs) -> "DummyQueryBuilder":
        for item in self.data:
            key = item.get("id") or item.get("case_id") or item.get("session_id")
            if key:
                _IN_MEMORY_DB[self.table_name].pop(key, None)
        self.data = []
        return self

    # ── Filters ──────────────────────────────────────────────────────────────

    def eq(self, column: str, value: Any) -> "DummyQueryBuilder":
        self.data = [r for r in self.data if r.get(column) == value]
        self.count_val = len(self.data)
        return self

    def lt(self, column: str, value: Any) -> "DummyQueryBuilder":
        self.data = [r for r in self.data if r.get(column, "") < str(value)]
        self.count_val = len(self.data)
        return self

    # ── Ordering / pagination ─────────────────────────────────────────────────

    def order(self, column: str, desc: bool = False) -> "DummyQueryBuilder":
        self.data.sort(key=lambda x: str(x.get(column, "")), reverse=desc)
        return self

    def limit(self, count: int) -> "DummyQueryBuilder":
        # Capture the pre-limit count for "count=exact" queries, then slice.
        self.count_val = len(self.data)
        self.data = self.data[:count]
        return self

    def range(self, start: int, end: int) -> "DummyQueryBuilder":
        self.count_val = len(self.data)
        self.data = self.data[start:end + 1]
        return self

    # ── Execution ─────────────────────────────────────────────────────────────

    def execute(self) -> "DummyResponse":
        """Apply any deferred update then return a DummyResponse."""
        if self._pending_update:
            for item in self.data:
                item.update(self._pending_update)
                # Persist back to the in-memory store
                key = item.get("id") or item.get("case_id") or item.get("session_id")
                if key:
                    _IN_MEMORY_DB[self.table_name][key] = item
            self._pending_update = None

        return DummyResponse(self.data, self.count_val)


class DummyResponse:
    """Mimics the Supabase Python client response object."""
    def __init__(self, data: list, count: int):
        self.data = data
        self.count = count


class DummySupabaseClient:
    def table(self, table_name: str):
        return DummyQueryBuilder(table_name)


def get_supabase():
    global _supabase_client
    if _supabase_client is not None:
        return _supabase_client

    url = os.getenv("SUPABASE_URL", "")
    key = os.getenv("SUPABASE_SERVICE_KEY") or os.getenv("SUPABASE_KEY", "")
    env = os.getenv("ENV", "development").lower()

    if url and key:
        try:
            from supabase import create_client
            _supabase_client = create_client(url, key)
            logger.info("Supabase client initialized successfully")
            return _supabase_client
        except Exception as e:
            if env == "production":
                raise RuntimeError(
                    f"FATAL: Cannot connect to Supabase in production: {e}. "
                    "Check SUPABASE_URL and SUPABASE_SERVICE_KEY."
                ) from e
            logger.warning(
                f"Failed to initialize Supabase: {e}. "
                "Falling back to in-memory store (local dev only)."
            )
    elif env == "production":
        raise RuntimeError(
            "FATAL: SUPABASE_URL and SUPABASE_SERVICE_KEY must be set in production. "
            "Copy .env.example to .env and fill in real values."
        )
    else:
        logger.warning(
            "SUPABASE_URL or SUPABASE_KEY not set. "
            "Using in-memory store — ALL DATA WILL BE LOST ON RESTART. "
            "This is only acceptable for local development."
        )

    _supabase_client = DummySupabaseClient()
    return _supabase_client


# ── Auth Handlers ─────────────────────────────────────────────────────────────

async def register_user(req: RegisterRequest) -> TokenResponse:
    db = get_supabase()
    now = datetime.now(timezone.utc).isoformat()
    user_id = str(uuid.uuid4())

    try:
        res = db.table("users").select("*").eq("email", req.email).execute()
        if res.data:
            raise HTTPException(status_code=400, detail="Email is already registered")
    except HTTPException:
        raise
    except Exception:
        pass

    hashed_pw = hash_password(req.password)
    user_row = {
        "id": user_id,
        "email": req.email,
        "password_hash": hashed_pw,
        "full_name": req.full_name,
        "is_active": True,
        "is_verified": False,
        "role": "user",
        "created_at": now,
    }

    try:
        db.table("users").insert(user_row).execute()
    except Exception as e:
        logger.warning(f"Register DB insert fallback: {e}")
        _IN_MEMORY_DB["users"][user_id] = user_row

    access_token = create_access_token(user_id, req.email)
    refresh_token = create_refresh_token(user_id)

    user_resp = UserResponse(
        id=user_id,
        email=req.email,
        full_name=req.full_name,
        is_active=True,
        is_verified=False,
        role="user",
        created_at=now,
    )

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=1800,
        user=user_resp,
    )


async def login_user(req: LoginRequest) -> TokenResponse:
    db = get_supabase()
    res = db.table("users").select("*").eq("email", req.email).execute()
    users = res.data or list(_IN_MEMORY_DB["users"].values())
    target_user = None
    for u in users:
        if u.get("email") == req.email:
            target_user = u
            break

    if not target_user or not verify_password(req.password, target_user.get("password_hash", "")):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    user_id = target_user["id"]
    token_version = target_user.get("token_version", 0)
    access_token = create_access_token(user_id, req.email, token_version=token_version)
    refresh_token = create_refresh_token(user_id)

    user_resp = UserResponse(
        id=user_id,
        email=target_user["email"],
        full_name=target_user.get("full_name"),
        is_active=target_user.get("is_active", True),
        is_verified=target_user.get("is_verified", False),
        role=target_user.get("role", "user"),
        created_at=target_user.get("created_at", datetime.now(timezone.utc).isoformat()),
    )

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=1800,
        user=user_resp,
    )


async def refresh_access_token(req: RefreshRequest) -> TokenResponse:
    payload = decode_token(req.refresh_token)
    if payload.get("type") != "refresh":
        raise HTTPException(status_code=401, detail="Invalid refresh token")

    user_id = payload.get("sub")
    user = await get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    new_access = create_access_token(user.id, user.email)
    new_refresh = create_refresh_token(user.id)

    return TokenResponse(
        access_token=new_access,
        refresh_token=new_refresh,
        token_type="bearer",
        expires_in=1800,
        user=user,
    )


async def logout_user(user_id: str) -> None:
    """Revoke all active tokens by incrementing the user's token_version."""
    db = get_supabase()
    try:
        # Fetch current version, default to 0
        res = db.table("users").select("token_version").eq("id", user_id).execute()
        current_version = 0
        if res.data:
            current_version = res.data[0].get("token_version") or 0
        db.table("users").update({"token_version": current_version + 1}).eq("id", user_id).execute()
        # Mirror in in-memory store if present
        if user_id in _IN_MEMORY_DB["users"]:
            _IN_MEMORY_DB["users"][user_id]["token_version"] = current_version + 1
        logger.info(f"User {user_id} logged out — token_version incremented to {current_version + 1}.")
    except Exception as e:
        logger.warning(f"Could not revoke tokens for user {user_id}: {e}")


async def get_user_by_id(user_id: str) -> Optional[UserResponse]:
    db = get_supabase()
    res = db.table("users").select("*").eq("id", user_id).execute()
    data = res.data
    if not data and user_id in _IN_MEMORY_DB["users"]:
        data = [_IN_MEMORY_DB["users"][user_id]]
    data = [d for d in (data or []) if d]
    if not data:
        return None
    u = data[0]
    return UserResponse(
        id=u["id"],
        email=u["email"],
        full_name=u.get("full_name"),
        is_active=u.get("is_active", True),
        is_verified=u.get("is_verified", False),
        role=u.get("role", "user"),
        created_at=u.get("created_at", datetime.now(timezone.utc).isoformat()),
        token_version=u.get("token_version", 0),
    )


async def get_user_token_version(user_id: str) -> int:
    """Return the stored token_version for the given user (used for token revocation)."""
    db = get_supabase()
    try:
        res = db.table("users").select("token_version").eq("id", user_id).execute()
        if res.data:
            return res.data[0].get("token_version") or 0
    except Exception:
        pass
    mem = _IN_MEMORY_DB["users"].get(user_id, {})
    return mem.get("token_version", 0)


async def change_user_password(user_id: str, req: ChangePasswordRequest) -> None:
    """Change user password. Verifies current_password before updating."""
    db = get_supabase()
    # Fetch the stored hash to verify old password
    res = db.table("users").select("password_hash").eq("id", user_id).execute()
    if not res.data and user_id not in _IN_MEMORY_DB["users"]:
        raise HTTPException(status_code=404, detail="User not found")
    stored_hash = (
        res.data[0]["password_hash"] if res.data
        else _IN_MEMORY_DB["users"][user_id].get("password_hash", "")
    )
    if not verify_password(req.current_password, stored_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    new_hash = hash_password(req.new_password)
    db.table("users").update({"password_hash": new_hash}).eq("id", user_id).execute()
    if user_id in _IN_MEMORY_DB["users"]:
        _IN_MEMORY_DB["users"][user_id]["password_hash"] = new_hash


# ── Case Operations ────────────────────────────────────────────────────────────

async def create_case(user_id: str, case_id: str, files_count: int) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    record = {
        "case_id": case_id,
        "user_id": user_id,
        "status": "processing",
        "files_count": files_count,
        "created_at": now,
    }
    db = get_supabase()
    try:
        db.table("cases").insert(record).execute()
    except Exception:
        _IN_MEMORY_DB["cases"][case_id] = record
    return record


async def update_case(case_id: str, status_str: str, result: Optional[dict] = None, error: Optional[str] = None) -> None:
    now = datetime.now(timezone.utc).isoformat()
    updates: Dict[str, Any] = {"status": status_str, "updated_at": now}
    if result:
        updates["result"] = result
    if error:
        updates["error"] = error
    if status_str in ("completed", "failed"):
        updates["completed_at"] = now

    db = get_supabase()
    try:
        db.table("cases").update(updates).eq("case_id", case_id).execute()
    except Exception:
        if case_id in _IN_MEMORY_DB["cases"]:
            _IN_MEMORY_DB["cases"][case_id].update(updates)


async def get_user_cases(user_id: str) -> List[dict]:
    db = get_supabase()
    try:
        res = db.table("cases").select("*").eq("user_id", user_id).order("created_at", desc=True).execute()
        if res.data:
            return res.data
    except Exception:
        pass
    return [c for c in _IN_MEMORY_DB["cases"].values() if c.get("user_id") == user_id]


async def get_case_by_id(case_id: str, user_id: str) -> Optional[dict]:
    db = get_supabase()
    try:
        res = db.table("cases").select("*").eq("case_id", case_id).eq("user_id", user_id).execute()
        if res.data:
            return res.data[0]
    except Exception:
        pass
    case = _IN_MEMORY_DB["cases"].get(case_id)
    if case and case.get("user_id") == user_id:
        return case
    return None


# ── Chat & Session Operations ──────────────────────────────────────────────────

async def create_chat_session(user_id: str, session_id: str, case_context: Optional[dict] = None) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    session_data = {
        "session_id": session_id,
        "user_id": user_id,
        "is_active": True,
        "case_context": case_context or {},
        "created_at": now,
    }
    db = get_supabase()
    try:
        db.table("chat_sessions").insert(session_data).execute()
    except Exception:
        _IN_MEMORY_DB["chat_sessions"][session_id] = session_data
    return session_data


async def get_user_sessions(user_id: str) -> List[dict]:
    db = get_supabase()
    try:
        res = db.table("chat_sessions").select("*").eq("user_id", user_id).order("created_at", desc=True).execute()
        if res.data:
            return res.data
    except Exception:
        pass
    return [s for s in _IN_MEMORY_DB["chat_sessions"].values() if s.get("user_id") == user_id]


async def save_chat_message(session_id: str, role: str, content: str, citations: Optional[list] = None, user_id: Optional[str] = None) -> dict:
    msg_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    record = {
        "id": msg_id,
        "session_id": session_id,
        "role": role,
        "content": content,
        "citations": citations or [],
        "user_id": user_id,
        "created_at": now,
    }
    db = get_supabase()
    try:
        db.table("chat_messages").insert(record).execute()
    except Exception:
        _IN_MEMORY_DB["chat_messages"][msg_id] = record
    return record


async def get_chat_history(session_id: str) -> List[dict]:
    db = get_supabase()
    try:
        res = db.table("chat_messages").select("*").eq("session_id", session_id).order("created_at", desc=False).execute()
        if res.data:
            return res.data
    except Exception:
        pass
    msgs = [m for m in _IN_MEMORY_DB["chat_messages"].values() if m.get("session_id") == session_id]
    msgs.sort(key=lambda x: x.get("created_at", ""))
    return msgs


async def get_recent_chat_history(session_id: str, limit: int = 5) -> List[dict]:
    history = await get_chat_history(session_id)
    return history[-limit:]


async def save_session_upload(session_id: str, file_name: str, file_type: str, indexed_chunks: int, metadata: Optional[dict] = None) -> dict:
    up_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    record = {
        "id": up_id,
        "session_id": session_id,
        "file_name": file_name,
        "file_type": file_type,
        "indexed_chunks": indexed_chunks,
        "metadata": metadata or {},
        "created_at": now,
    }
    db = get_supabase()
    try:
        db.table("session_uploads").insert(record).execute()
    except Exception:
        _IN_MEMORY_DB["session_uploads"][up_id] = record
    return record


async def get_session_uploads(session_id: str) -> List[dict]:
    db = get_supabase()
    try:
        res = db.table("session_uploads").select("*").eq("session_id", session_id).execute()
        if res.data:
            return res.data
    except Exception:
        pass
    return [u for u in _IN_MEMORY_DB["session_uploads"].values() if u.get("session_id") == session_id]


async def log_audit_event(action: str, user_id: Optional[str] = None, resource_type: str = "", resource_id: str = "", metadata: Optional[dict] = None) -> dict:
    event_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    record = {
        "id": event_id,
        "action": action,
        "user_id": user_id,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "metadata": metadata or {},
        "created_at": now,
    }
    db = get_supabase()
    try:
        db.table("audit_logs").insert(record).execute()
    except Exception:
        _IN_MEMORY_DB["audit_logs"][event_id] = record
    return record


async def get_audit_events(user_id: str, limit: int = 50, offset: int = 0) -> List[dict]:
    db = get_supabase()
    try:
        res = db.table("audit_logs").select("*").eq("user_id", user_id).order("created_at", desc=True).range(offset, offset + limit - 1).execute()
        if res.data:
            return res.data
    except Exception:
        pass
    events = [e for e in _IN_MEMORY_DB["audit_logs"].values() if e.get("user_id") == user_id]
    events.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return events[offset:offset + limit]
