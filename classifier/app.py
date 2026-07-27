import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from fastapi import FastAPI
from classifier.main import router
import uvicorn

app = FastAPI(title="Crime Classification Service", version="1.1.0")
app.include_router(router)


@app.get("/")
async def root():
    return {
        "message": "Crime Classification Service",
        "version": "1.0.0",
        "docs": "/docs",
        "endpoints": {
            "health": "/classifier/health",
            "classify": "/classifier/classify",
            "metrics": "/classifier/metrics",
        },
    }


if __name__ == "__main__":
    port = int(os.getenv("CLASSIFIER_PORT", "8002"))
    uvicorn.run(app, host="0.0.0.0", port=port)
