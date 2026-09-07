# Project Analysis Report: AI Cybercrime Evidence Builder

**Date of Analysis:** September 7, 2026  
**Target Repository:** `/mnt/F/projects/cybercrime` (`youssef-113/cybercrime`)  
**Analysis Focus:** System Architecture, Code Inspection, API Mappings, Runtime Failure Points, Disconnected Components, and Missing Features.

---

## 1. Executive Summary

The **AI Cybercrime Evidence Builder** is a legal-tech decision-support platform tailored for Egyptian Cybercrime Law (Law No. 175 of 2018). The system processes digital evidence (images, chat screenshots, PDFs, text) through an automated AI pipeline involving OCR text extraction, Arabic text normalization, crime classification, hybrid legal Retrieval-Augmented Generation (RAG), LangGraph multi-agent claim verification, and complaint report PDF generation.

### Key Findings Overview
- **Overall Code Architecture Quality:** High domain modeling and modular design. Individual services (`ocr`, `classifier`, `rag`, `verification`, `pdf`) contain well-written logic with robust fallbacks.
- **Critical System Blockers:**
  1. **Missing Core Module (`services/database/database.py`):** The main API Gateway (`api/main.py`) and Celery tasks (`api/tasks.py`) fail to import on startup due to missing database handlers (`register_user`, `login_user`, `get_user_by_id`, `create_case`, etc.).
  2. **Event Loop Conflict in `integrated_service.py`:** `/analyze/verify` calls `asyncio.run(run_verification_graph(...))` inside an async FastAPI handler, causing a `RuntimeError: asyncio.run() cannot be called from a running event loop`.
  3. **Mismatched API Routes:** Proxy routes in `api/main.py` target `/api/v1/ocr/*`, whereas `ocr/main.py` defines `/ocr/jobs/*`, leading to 404 errors on job polling and upload.
  4. **Missing Standalone Chatbot Service:** `api/main.py` proxies chat queries to a `chatbot` service endpoint (`/chat`), but no dedicated `/chat` module or standalone microservice exists in the repository.
  5. **Degraded Arabic Vector Search:** RAG embedding was changed to `sentence-transformers/all-MiniLM-L6-v2` (English-biased), reducing dense vector recall for Arabic legal text.

---

## 2. Architecture & Pipeline Overview

```
                      ┌─────────────────────────────────────────┐
                      │    API Gateway (api/main.py :8000)       │
                      │ (Auth, Sessions, Admin, User RAG, SSE)  │
                      └────────────────────┬────────────────────┘
                                           │
         ┌──────────────────┬──────────────┼──────────────┬──────────────────┐
         ▼                  ▼              ▼              ▼                  ▼
┌────────────────┐  ┌───────────────┐ ┌──────────┐ ┌───────────────┐  ┌────────────┐
│   OCR Service  │  │  Classifier   │ │   RAG    │ │ Verification  │  │    PDF     │
│   (Port 8001)  │  │  (Port 8004)  │ │(Port 8003)│ │(Port 8000/8002)│  │(Port 8002) │
│                │  │               │ │          │ │               │  │            │
│ Surya OCR +    │  │ HF/Groq/Ollama│ │ ChromaDB │ │ LangGraph     │  │ WeasyPrint │
│ Paddle + Qwen  │  │ Crime Detect. │ │ Hybrid   │ │ Attacker/Judge│  │ Jinja2 RTL │
└────────────────┘  └───────────────┘ └──────────┘ └───────────────┘  └────────────┘
```

### The Standard Pipeline Workflow
1. **Evidence Upload:** User uploads file(s) via `POST /api/analyze` or `POST /analyze`.
2. **OCR Extraction (`ocr/`):** Surya OCR / PaddleOCR extracts text; regex & Qwen extract entities (phones, amounts, IBANs, dates).
3. **Arabic Normalization:** Diacritics removal, Alef unification (`أ`, `إ`, `آ` → `ا`), Tatweel removal, and character reshaping.
4. **Crime Classification (`classifier/`):** Text + entities sent to Qwen/Groq model to categorize into 15 defined crime types (e.g., blackmail, fraud, defamation).
5. **Legal RAG Retrieval (`rag/`):** Query transformation (HyDE / RAG Fusion) + ChromaDB vector search + BM25 keyword matching against Law 175/2018 articles + cross-encoder reranking.
6. **Multi-Agent Claim Verification (`verification/`):** LangGraph execution loop where an **Attacker Agent** challenges claims and a **Judge Agent** evaluates evidence against law articles to produce a 0–100 score and grade (STRONG/MEDIUM/WEAK).
7. **Report Generation (`pdf/`):** Render HTML template via Jinja2 and compile to RTL PDF using WeasyPrint.

---

## 3. Detailed Component Code Analysis

### 3.1 API Gateway (`api/main.py` & `api/`)
- **Role:** Central entry point (Port 8000) managing authentication, user sessions, case management, proxying to subservices, and admin functions.
- **Strengths:** Includes rate-limiting (SlowAPI), Server-Sent Events (SSE) for case progress streaming, and input sanitization (`services/security/security.py`).
- **Code Defects:**
  - **Fatal Import Error:** Line 19–38 imports `services.security`, `services.auth`, and `services.database.database`. These paths are wrong or missing (`services/database/database.py` is absent).
  - **Route Misalignment:** Proxy functions targeting OCR jobs use `/api/v1/ocr/...`, which does not exist on the OCR service.

### 3.2 Integrated Pipeline Service (`integrated_service.py`)
- **Role:** Monolithic single-process orchestrator (Port 8002) exposing `/analyze`, `/analyze/verify`, `/query`, and `/reports`.
- **Strengths:** Operates without requiring HTTP microservice hops by loading modules directly.
- **Code Defects:**
  - **Async Event Loop Crash:** `_run_verification()` executes `asyncio.run(run_verification_graph(...))` inside the async `/analyze/verify` route, causing a runtime crash.

### 3.3 OCR Intelligence Service (`ocr/`)
- **Role:** Handles document validation (magic bytes), optical character recognition, and entity extraction.
- **Modules:**
  - `ocr_engine.py`: Encapsulates Surya OCR engine with circuit breaker metrics.
  - `reasoning.py`: Local Qwen / Groq reasoning layer for entity structuring.
  - `arabic_utils.py`: Text normalization pipeline.
  - `entities.py`: Extracts phone numbers, IBANs, URLs, emails, dates, and financial amounts.
- **Strengths:** Excellent fallback logic (Surya -> PaddleOCR) and Arabic text preprocessing.
- **Code Defects:** CPU execution of Qwen (`Qwen2.5-1.5B`) takes 3–5 minutes per request if GPU/Groq API key is missing.

### 3.4 Crime Classifier Service (`classifier/`)
- **Role:** Categorizes text into 15 Egyptian cybercrime categories.
- **Modules:**
  - `crime_definitions.py`: Strict crime taxonomy definitions.
  - `article_mapping.py`: Static mapping from crime types to Law 175/2018 article numbers.
  - `main.py`: Prompt builder and response parser with regex JSON fallback.
- **Strengths:** Provider-agnostic LLM interface (`services/common/llm_client.py`) supporting Ollama, HuggingFace, and Groq.

### 3.5 Legal RAG Service (`rag/`)
- **Role:** Multi-tenant retrieval engine for legal articles.
- **Modules:**
  - `retriever.py`: Combined dense vector search and sparse BM25 keyword search.
  - `chunker.py`: Parent-child recursive text splitter.
  - `citations.py`: Verifies that cited articles exist in ChromaDB and match the crime type.
  - `cache.py`: FAISS + Redis semantic cache layer.
- **Strengths:** Multi-tenancy support via tenant namespaces.
- **Code Defects:** Switched from `intfloat/multilingual-e5-small` to `sentence-transformers/all-MiniLM-L6-v2`, drastically reducing Arabic vector search accuracy.

### 3.6 Multi-Agent Verification Service (`verification/`)
- **Role:** LangGraph-based claim validation engine.
- **Modules:**
  - `graph.py`: State graph defining `attacker_challenge` -> `judge_evaluate` loop (max 3 rounds).
  - `agents.py`: Attacker (adversarial challenge) and Judge (evidence validation) agents.
  - `scoring.py`: 0–100 score calculator based on evidence factors (explicit threat, financial demand, contact info, date timestamps).
  - `timeline.py`: Timeline event parser and gap analyzer.
  - `database.py` & `supabase_store.py`: Persistence layer for verification rounds (SQLite fallback).
- **Strengths:** Robust multi-agent debate design with transparent scoring breakdown.

### 3.7 PDF Generation Service (`pdf/`)
- **Role:** Generates legal complaint PDFs in Arabic (RTL).
- **Modules:**
  - `generate.py`: Jinja2 template renderer + WeasyPrint HTML-to-PDF compiler using `Amiri-Regular.ttf` font.
- **Strengths:** Native Arabic RTL support with proper font embedding.

---

## 4. Detailed API Endpoints Analysis & Route Mapping

### 4.1 API Gateway (`api/main.py`) — Port 8000

| HTTP Method | Path | Status / Functionality | Notes / Disconnection |
|---|---|---|---|
| `GET` | `/api/health` | Working | Aggregates health across subservices & DB |
| `GET` | `/api/health/aggregate` | Working | Aggregates LLM status & active progress |
| `GET` | `/api/metrics` | Broken | Fails when accessing `get_supabase()` |
| `POST` | `/api/auth/register` | Broken | Imports missing `register_user` from database.py |
| `POST` | `/api/auth/login` | Broken | Imports missing `login_user` from database.py |
| `POST` | `/api/auth/refresh` | Broken | Imports missing `refresh_access_token` |
| `POST` | `/api/auth/logout` | Broken | Imports missing `logout_user` |
| `GET` | `/api/auth/me` | Broken | Fails via middleware `get_user_by_id` |
| `POST` | `/api/analyze` | Broken | Imports missing database functions |
| `POST` | `/api/analyze/json` | Broken | Imports missing database functions |
| `GET` | `/api/cases` | Broken | Imports missing `get_user_cases` |
| `GET` | `/api/cases/{case_id}` | Broken | Imports missing `get_case_by_id` |
| `GET` | `/api/cases/{case_id}/events` | Working (SSE) | Event stream for live progress |
| `GET` | `/api/pdf/{case_id}` | Broken | Fails when fetching case data from database |
| `POST` | `/api/verify` | Working | Proxies to verification microservice |
| `GET` | `/api/verifications` | Working | Proxies to verification microservice |
| `POST` | `/api/chat` | Disconnected | Target `/chat` service is not implemented |
| `POST` | `/api/chat/upload` | Working | Performs OCR and indexes user RAG docs |
| `POST` | `/api/ocr/extract` | Working | Proxies to OCR service |
| `POST` | `/api/ocr/jobs/upload` | **Mismatched 404** | Proxies to `/api/v1/ocr/upload` instead of `/ocr/jobs/upload` |
| `GET` | `/api/ocr/jobs/{id}/status`| **Mismatched 404** | Proxies to `/api/v1/ocr/status/{id}` instead of `/ocr/jobs/{id}` |
| `POST` | `/api/retrieve` | Working | Proxies to RAG service |
| `POST` | `/api/classify` | Working | Proxies to Classifier service |
| `GET` | `/api/admin/*` | Broken | Fails on missing Supabase database handlers |

---

### 4.2 Integrated Service (`integrated_service.py`) — Port 8002

| HTTP Method | Path | Status | Description |
|---|---|---|---|
| `GET` | `/health` | Working | Checks component imports (OCR, RAG, Verification, PDF) |
| `POST` | `/analyze` | Working | OCR -> Classification -> RAG retrieval |
| `POST` | `/analyze/verify` | **Runtime Crash** | Crashes due to nested `asyncio.run()` call |
| `POST` | `/query` | Working | RAG law retrieval endpoint |
| `GET` | `/reports` | Working | Lists generated PDF report files |
| `GET` | `/reports/{case_id}/pdf` | Working | Downloads generated PDF complaint report |

---

### 4.3 Microservices Endpoints Summary

#### OCR Service (`ocr/main.py`) — Port 8001
- `GET /ocr/health` — Engine health & limits
- `GET /ocr/engines/status` — Surya & Qwen metrics
- `POST /ocr/extract` — Single file extraction
- `POST /ocr/extract/batch` — Multi-file batch processing
- `POST /ocr/jobs/upload` — Async Celery job upload
- `GET /ocr/jobs/{job_id}` — Job status check
- `GET /ocr/jobs/{job_id}/result` — Job result retrieval

#### Classifier Service (`classifier/main.py`) — Port 8004
- `GET /classifier/health` — LLM & Redis status
- `POST /classifier/classify` — Crime classification endpoint

#### RAG Service (`rag/main.py`) — Port 8003
- `GET /rag/health` — ChromaDB & Redis status
- `POST /rag/retrieve` — Hybrid search for Law 175/2018 articles
- `POST /rag/index` — Index legal articles into vector store
- `POST /rag/faithfulness` — LLM output hallucination check

#### Verification Service (`verification/main.py`)
- `GET /verification/health` — DB & LLM check
- `POST /verification/verify` — Executes LangGraph verification graph
- `GET /verification/cases` — List stored verification runs

#### PDF Service (`pdf/main.py`)
- `GET /pdf/health` — WeasyPrint & directory write check
- `POST /pdf/generate` — Generate PDF file on disk
- `POST /pdf/generate-download` — Stream PDF response

---

## 5. Critical Issues, Missing & Disconnected Features

### Issue 1: Missing Core Database Layer (`services/database/database.py`)
- **Impact:** HIGH (System-wide API Gateway failure).
- **Details:** `api/main.py` imports 20+ functions from `services.database.database`. Neither `services/database/` nor `database.py` exists in the repository.
- **Affected Endpoints:** Auth (`/auth/*`), Cases (`/cases/*`), Sessions (`/sessions/*`), Audit (`/audit/*`), Admin (`/admin/*`).

### Issue 2: Event Loop Exception in `integrated_service.py`
- **Impact:** HIGH (`/analyze/verify` endpoint broken).
- **Details:** Line 203 in `integrated_service.py` calls `asyncio.run(run_verification_graph(...))` inside an `async def` FastAPI handler.
- **Fix:** Replace `asyncio.run(...)` with `await run_verification_graph(...)`.

### Issue 3: Disconnected Chatbot Microservice
- **Impact:** MEDIUM (Chat assistant unavailable).
- **Details:** `api/main.py` forwards `/api/chat` requests to `SERVICE_URLS['chatbot']` (`/chat`), but there is no `chat/` microservice or router configured in the backend.

### Issue 4: OCR Job Proxy Route Mismatch
- **Impact:** MEDIUM (Async OCR job polling through API gateway fails with 404).
- **Details:** `api/main.py` calls `${OCR_SERVICE_URL}/api/v1/ocr/*`, while `ocr/main.py` mounts `/ocr/jobs/*`.

### Issue 5: RAG Embedding Model Degradation for Arabic
- **Impact:** MEDIUM (Reduced retrieval precision).
- **Details:** `rag/config.py` uses `sentence-transformers/all-MiniLM-L6-v2`, which lacks proper Arabic semantic alignment compared to `multilingual-e5-small` or `text-embedding-3-small`.

---

## 6. Recommendations & Remediation Plan

1. **Implement `services/database/database.py`:**
   - Create Supabase PostgreSQL integration supplying missing user, case, session, message, and audit database functions.
   - Fix imports in `api/main.py`, `auth/middleware.py`, and `api/tasks.py`.

2. **Fix `integrated_service.py` Async Call:**
   - Change `asyncio.run(run_verification_graph(...))` to direct `await run_verification_graph(...)`.

3. **Align API Gateway Proxy Routes:**
   - Update `api/main.py` OCR job endpoint URLs to match `/ocr/jobs/*`.

4. **Implement Chatbot Route or Standalone Service:**
   - Add a lightweight `chat/` router utilizing local/cloud LLM + context from session uploads and law RAG.

5. **Upgrade Arabic RAG Embedding Model:**
   - Use an Arabic-optimized embedding model such as `intfloat/multilingual-e5-base` or `BAAI/bge-m3`.

---
*Report generated automatically by AI Code Analyzer.*
