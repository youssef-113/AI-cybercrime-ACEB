import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVICE_DIR = os.path.dirname(os.path.abspath(__file__))

for p in [PROJECT_ROOT, SERVICE_DIR]:
    if p not in sys.path:
        sys.path.insert(0, p)

from fastapi import FastAPI
# Use importlib to load the router from the sibling main.py reliably
# regardless of the working directory or sys.path order.
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location(
    "chat.main",
    os.path.join(SERVICE_DIR, "main.py"),
)
_chat_main = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_chat_main)
router = _chat_main.router
import uvicorn

app = FastAPI(title="Chatbot Service", version="1.0.0")
app.include_router(router)


@app.get("/")
async def root():
    return {
        "message": "Legal Chatbot Service",
        "version": "1.0.0",
        "endpoints": {
            "health": "/chat/health",
            "chat": "/chat/chat",
            "pdf_trigger": "/chat/pdf_trigger",
        },
    }


if __name__ == "__main__":
    port = int(os.getenv("CHAT_PORT", "8005"))
    uvicorn.run(app, host="0.0.0.0", port=port)
