import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from fastapi import FastAPI
from rag.main import router
import uvicorn

app = FastAPI(title="RAG Legal Retrieval Service", version="2.0.0")
app.include_router(router)


@app.get("/")
async def root():
    return {
        "message": "RAG Legal Retrieval Service",
        "version": "2.0.0",
        "docs": "/docs",
        "endpoints": {
            "health": "/rag/health",
            "retrieve": "/rag/retrieve",
            "index": "/rag/index",
            "stats": "/rag/stats",
        },
    }


if __name__ == "__main__":
    port = int(os.getenv("RAG_PORT", "8003"))
    uvicorn.run(app, host="0.0.0.0", port=port)
