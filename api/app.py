"""API Gateway App Entry Point (Port 8000) with CORS and all service routers mounted."""
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVICE_DIR = os.path.dirname(os.path.abspath(__file__))

for p in [PROJECT_ROOT, SERVICE_DIR]:
    if p not in sys.path:
        sys.path.insert(0, p)

from fastapi import FastAPI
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

app = FastAPI(
    title="AI Cybercrime Evidence Builder - API Gateway",
    description="Unified API Gateway for Cybercrime Evidence Analysis, Auth, RAG, Multi-Agent Verification, and PDF Export",
    version="2.1.0"
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# CORS configuration to allow cross-origin requests from the React frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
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
