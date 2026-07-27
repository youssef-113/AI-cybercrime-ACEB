import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVICE_DIR = os.path.dirname(os.path.abspath(__file__))

for p in [PROJECT_ROOT, SERVICE_DIR]:
    if p not in sys.path:
        sys.path.insert(0, p)

from fastapi import FastAPI
from main import router
import uvicorn

app = FastAPI(title="OCR Intelligence Service", version="2.1.0")
app.include_router(router)


@app.get("/")
async def root():
    return {
        "message": "OCR Intelligence Service",
        "version": "2.0.0",
        "docs": "/docs",
        "endpoints": {
            "health": "/ocr/health",
            "extract": "/ocr/extract",
            "batch": "/ocr/extract/batch",
            "engines": "/ocr/engines/status",
        },
    }


if __name__ == "__main__":
    port = int(os.getenv("OCR_PORT", "8001"))
    uvicorn.run(app, host="0.0.0.0", port=port)
