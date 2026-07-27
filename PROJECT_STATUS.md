# Cybercrime OCR Services — Project Status

## Architecture

```
┌──────────────┐     ┌────────────────┐     ┌──────────────────┐
│  OCR Service │────▶│ Classifier     │────▶│  RAG Service     │
│  (Port 8001) │     │ (Port 8004)    │     │  (Port 8003)     │
│              │     │                │     │                  │
│  Surya OCR   │     │  Qwen (HF API) │     │  ChromaDB        │
│  + Qwen CPU  │     │  Crime Class.  │     │  24 chunks       │
└──────┬───────┘     └────────────────┘     └────────┬─────────┘
       │                                             │
       └──────────────┬──────────────────────────────┘
                      │
             ┌────────▼────────┐
             │  Integrated     │
             │  (Port 8002)    │
             │                 │
             │  OCR + RAG      │
             │  Combined       │
             └─────────────────┘
```

## Running Services (all 4 processes active)

| Service | Port | Status | Notes |
|---------|------|--------|-------|
| **OCR** | 8001 | ✅ Running | Surya OCR loaded, Qwen on CPU |
| **Classifier** | 8004 | ✅ Running | HF Inference API (no Groq) |
| **RAG** | 8003 | ✅ Running | ChromaDB persistent, 24 chunks indexed |
| **Integrated** | 8002 | ✅ Running | Combines OCR + RAG pipeline |

## What Works

### ✅ OCR Service (Port 8001)
- Surya OCR model (detection + recognition) loaded on CPU
- Arabic text detection and normalization
- Entity extraction (phones, emails, amounts, dates, etc.)
- Qwen2.5-1.5B-Instruct for crime classification reasoning
- Endpoints: `GET /`, `POST /ocr/extract`, `POST /ocr/extract/batch`

### ✅ Classifier Service (Port 8004)
- Crime type classification via HuggingFace Inference API (Qwen2.5-1.5B)
- 15 cybercrime types supported (blackmail, fraud, phishing, threat, etc.)
- Validation notes and article mapping
- Health check passing: `GET /classifier/health` → `{"llm":"ok"}`
- Endpoints: `GET /classifier/health`, `POST /classifier/classify`

### ✅ RAG Service (Port 8003)
- ChromaDB with 12 Egyptian law articles indexed (24 chunks)
- Article mapping from Law 175/2018 (Anti-Cybercrime)
- Hybrid retrieval (vector + keyword)
- Citation validation
- Health check passing: `GET /rag/health` → `chroma":"ok"`
- Endpoints: `GET /rag/health`, `POST /rag/retrieve`, `POST /rag/index`

### ✅ Integrated Service (Port 8002)
- Combined OCR → Classification → RAG pipeline
- Single `POST /analyze` endpoint for full document analysis
- `POST /query` for direct RAG queries
- Endpoints: `GET /health`, `POST /analyze`, `POST /query`

### ✅ Shared Infrastructure (`services/common/`)
- `celery_app.py` — Celery configuration for async tasks
- `llm_client.py` — Provider-agnostic LLM client (supports HuggingFace, Groq, Ollama)
- `cache.py` — Redis cache wrapper (gracefully degrades if Redis unavailable)

## What Has Issues

### ⚠️ OCR Qwen on CPU is very slow
- **Problem**: Qwen2.5-1.5B-Instruct inference on CPU takes 3-5+ minutes per request
- **Fix**: Set up `LLM_PROVIDER=groq` with a valid `GROQ_API_KEY` for 10x faster responses
- **Alternative**: Run Ollama with Qwen model on a GPU machine

### ⚠️ RAG embedding model changed
- `intfloat/multilingual-e5-small` failed to download (slow connection)
- **Fix**: Switched to `sentence-transformers/all-MiniLM-L6-v2` (already cached)
- Arabic search quality may be reduced with this model

### ⚠️ ChromaDB health slow
- First ChromaDB connection takes ~10 seconds
- Subsequent calls are fast

### ⚠️ No Redis/Celery
- Redis and Celery workers are optional — services degrade gracefully
- Semantic cache disabled
- Async job processing unavailable

## What Was Fixed/Created (This Session)

| File | Change |
|------|--------|
| `services/common/__init__.py` | Created |
| `services/common/celery_app.py` | Created — Celery config |
| `services/common/llm_client.py` | Created + updated — HuggingFace, Groq, Ollama support |
| `services/common/cache.py` | Created — Redis wrapper |
| `classifier/__init__.py` | Fixed — added sys.path for project root |
| `classifier/app.py` | **Created** — FastAPI app entry point |
| `classifier/main.py` | Fixed health check — added HuggingFace provider check |
| `rag/__init__.py` | Fixed — added sys.path for project root |
| `rag/app.py` | **Created** — FastAPI app entry point |
| `rag/main.py` | Fixed health check — simplified, no timeout |
| `rag/config.py` | Updated embedding model to cached MiniLM-L6-v2 |
| `ocr/__init__.py` | Fixed — added sys.path for service dir |
| `ocr/app.py` | Updated — proper path setup |
| `ocr/models.py` | Fixed — added missing `ExtractedEntity` class |
| `ocr/chroma_store.py` | Fixed — ChromaDB HTTP timeout handling |
| `ocr/reasoning.py` | Fixed — CUDA detection to prevent hangs on broken GPU |
| `integrated_service.py` | Rewritten — proper imports, health endpoint, root route |
| `.env` | Updated — added LLM_PROVIDER, HF_LLM_MODEL, EMBEDDING_MODEL_NAME |
| `rag/data/egyptian_cybercrime_laws.json` | **Created** — 12 Egyptian cybercrime law articles |
| `run_all.sh` | **Created** |
| `stop_all.sh` | **Created** |
| `status.sh` | **Created** |
| `test_pipeline.sh` | **Created** |
| Dockerfiles | Updated entry points to use app:app |

## Quick Start

```bash
# Start all services
cd /mnt/F/projects/ocr
CUDA_VISIBLE_DEVICES="" bash run_all.sh

# Check status
bash status.sh

# Run pipeline test
bash test_pipeline.sh

# Stop all
bash stop_all.sh
```

## Key Config in `.env`

```
LLM_PROVIDER=huggingface       # Options: huggingface, groq, ollama
LLM_MODEL=Qwen/Qwen2.5-1.5B-Instruct
HF_TOKEN=hf_...                # Your HuggingFace token
GROQ_API_KEY=gsk_...           # Optional: for Groq (much faster)
CHROMA_COLLECTION=egyptian_law
EMBEDDING_MODEL_NAME=sentence-transformers/all-MiniLM-L6-v2
```

## Next Steps (if needed)

1. **Set `GROQ_API_KEY`** in `.env` and `LLM_PROVIDER=groq` for fast classification
2. **Add more law articles** to `rag/data/` and re-index via `POST /rag/index`
3. **Install Redis** for caching and async job support
4. **Switch to GPU** for local Qwen inference (set `CUDA_VISIBLE_DEVICES=0`)
