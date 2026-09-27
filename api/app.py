"""API Gateway App Entry Point (Port 8000) with CORS and all service routers mounted."""
import os
import sys
import logging

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVICE_DIR = os.path.dirname(os.path.abspath(__file__))

for p in [PROJECT_ROOT, SERVICE_DIR]:
    if p not in sys.path:
        sys.path.insert(0, p)

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from api.main import router as api_router, limiter
from ocr.main import router as ocr_router
from classifier.main import router as classifier_router
from rag.main import router as rag_router
from verification.main import router as verification_router
from pdf.main import router as pdf_router
from chat.main import router as chat_router

logger = logging.getLogger("api.app")

# ── Startup config validation ─────────────────────────────────────────────────
_REQUIRED_ENV_VARS = ["JWT_SECRET_KEY", "SUPABASE_URL", "SUPABASE_SERVICE_KEY"]

def _validate_config() -> None:
    """Raise at startup if required environment variables are missing or insecure."""
    missing = [k for k in _REQUIRED_ENV_VARS if not os.getenv(k)]
    if missing:
        raise RuntimeError(
            f"FATAL: Missing required environment variables: {', '.join(missing)}. "
            f"Copy .env.example to .env and fill in real values."
        )
    jwt_key = os.getenv("JWT_SECRET_KEY", "")
    if jwt_key in ("change-me-in-production-use-strong-key", "") or len(jwt_key) < 32:
        env = os.getenv("ENV", "development").lower()
        if env == "production":
            raise RuntimeError(
                "FATAL: JWT_SECRET_KEY is insecure. Generate with: "
                "python -c \"import secrets; print(secrets.token_hex(32))\""
            )
        else:
            logger.warning(
                "JWT_SECRET_KEY is weak or using the default fallback. "
                "This is only acceptable in local development."
            )

_validate_config()

app = FastAPI(
    title="AI Cybercrime Evidence Builder - API Gateway",
    description="Unified API Gateway for Cybercrime Evidence Analysis, Auth, RAG, Multi-Agent Verification, and PDF Export",
    version="2.1.0"
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# ── Security response headers middleware ───────────────────────────────────────
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response: Response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if os.getenv("ENV", "development").lower() == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response

# ── CORS: env-driven allowlist (never use wildcard with credentials) ──────────
_raw_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://localhost:3000")
ALLOWED_ORIGINS = [o.strip() for o in _raw_origins.split(",") if o.strip()]

# CORS configuration to allow cross-origin requests from the React frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["Authorization", "Content-Type", "X-Session-ID", "X-Tenant-ID", "Accept"],
)

# Mount all service routers
app.include_router(api_router)
app.include_router(ocr_router)
app.include_router(classifier_router)
app.include_router(rag_router)
app.include_router(verification_router)
app.include_router(pdf_router)
app.include_router(chat_router)


@app.get("/")
async def root():
    return {
        "service": "AI Cybercrime Evidence Builder - API Gateway",
        "version": "2.1.0",
        "docs": "/docs",
        "health": "/api/health",
        "routes": {
            "gateway_api": "/api",
            "ocr": "/ocr",
            "classifier": "/classifier",
            "rag": "/rag",
            "verification": "/verification",
            "pdf": "/pdf",
            "chat": "/chat",
        }
    }


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=port)
