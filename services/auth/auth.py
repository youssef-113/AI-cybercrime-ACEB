"""Explicit re-exports from auth.auth for the services.auth namespace.

Why this file exists
--------------------
Several modules import from ``services.auth.auth`` (the services-layer path).
Rather than a fragile ``from auth.auth import *`` wildcard that hides all
exported names from linters and IDEs, this file re-exports every public symbol
explicitly so that:
  - Static analysis tools (mypy, pylint, IDEs) can resolve all names.
  - Callers can ``from services.auth.auth import Foo`` without ambiguity.
  - Changing a name in ``auth.auth`` causes an explicit ImportError here
    instead of a silent runtime AttributeError downstream.
"""
from auth.auth import (  # noqa: F401
    # ── Pydantic request / response models ───────────────────────────────────
    RegisterRequest,
    LoginRequest,
    TokenResponse,
    RefreshRequest,
    ChangePasswordRequest,
    UserResponse,
    # ── Token helpers ────────────────────────────────────────────────────────
    create_access_token,
    create_refresh_token,
    decode_token,
    # ── Password helpers ─────────────────────────────────────────────────────
    hash_password,
    verify_password,
)
