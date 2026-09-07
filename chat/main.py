"""Chatbot Service - Legal Assistant with RAG Context"""
import os
import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services.common.llm_client import llm_request

logger = logging.getLogger("chat.main")

router = APIRouter(prefix="/chat")


class ChatMessageRequest(BaseModel):
    session_id: str
    user_message: str
    case_context: Optional[Dict[str, Any]] = None
    language: str = "ar"
    history: Optional[List[Dict[str, str]]] = None


class ChatPdfTriggerRequest(BaseModel):
    session_id: str


@router.get("/health")
def health() -> Dict[str, str]:
    return {
        "status": "healthy",
        "service": "chatbot",
        "version": "1.0.0",
        "llm_provider": os.getenv("LLM_PROVIDER", "groq"),
    }


@router.post("/chat")
async def chat_endpoint(request: ChatMessageRequest) -> Dict[str, Any]:
    """Chat endpoint combining RAG law retrieval + LLM response generation."""
    try:
        context_text = ""
        citations = []
        crime_type = ""

        if request.case_context:
            crime_type = request.case_context.get("classification", {}).get("crime_type", "") or request.case_context.get("crime_type", "")
            summary = request.case_context.get("summary", "")
            user_docs = request.case_context.get("user_documents", [])
            
            if summary:
                context_text += f"Evidence Summary: {summary}\n"
            if crime_type:
                context_text += f"Crime Type: {crime_type}\n"
            if user_docs:
                context_text += "Uploaded Evidence Documents:\n"
                for doc in user_docs[:3]:
                    context_text += f"- {doc.get('text', '')[:300]}\n"

        # RAG retrieval for relevant laws
        retrieved_laws = []
        try:
            from rag.retriever import retrieve_and_validate
            query = f"{crime_type}: {request.user_message}" if crime_type else request.user_message
            rag_res = retrieve_and_validate(query=query, top_k=3)
            for r in rag_res.get("results", [])[:3]:
                meta = r.metadata or {}
                art_num = meta.get("article_number", "Unknown")
                law_title = meta.get("law", "Egyptian Law 175/2018")
                text_snippet = r.text[:300]
                retrieved_laws.append(f"Article {art_num} ({law_title}): {text_snippet}")
                citations.append({
                    "article_number": str(art_num),
                    "law": str(law_title),
                    "text": text_snippet,
                })
        except Exception as e:
            logger.warning(f"RAG retrieval during chat failed: {e}")

        if retrieved_laws:
            context_text += "\nRelevant Egyptian Laws:\n" + "\n".join(retrieved_laws)

        # Build System Prompt
        sys_instructions = (
            "You are an Egyptian Cybercrime Legal Assistant AI (مساعد القانون السيبراني المصري). "
            "Help the user structure their complaint and understand Egyptian Law No. 175 of 2018. "
            "Answer politely, accurately, and professionally in Arabic unless requested otherwise. "
            "Ground your answer in the provided legal context and evidence."
        )

        prompt_parts = [sys_instructions]
        if context_text:
            prompt_parts.append(f"Context:\n{context_text}")

        if request.history:
            prompt_parts.append("Recent Conversation:")
            for pair in request.history[-3:]:
                prompt_parts.append(f"User: {pair.get('user', '')}")
                prompt_parts.append(f"Assistant: {pair.get('assistant', '')}")

        prompt_parts.append(f"User: {request.user_message}")
        prompt_parts.append("Assistant:")

        full_prompt = "\n\n".join(prompt_parts)

        # Call LLM (favoring Groq as configured)
        reply = await llm_request(full_prompt, max_tokens=800, temperature=0.3)

        if not reply or not reply.strip():
            reply = "أعتذر، حدث خطأ في معالجة طلبك. يرجى إدخال تفاصيل إضافية أو إعادة المحاولة."

        return {
            "reply": reply,
            "citations": citations,
            "session_id": request.session_id,
        }

    except Exception as e:
        logger.error(f"Chatbot generation failed: {e}")
        raise HTTPException(status_code=500, detail=f"Chat generation error: {e}")


@router.post("/chat/pdf_trigger")
async def chat_pdf_trigger(request: ChatPdfTriggerRequest) -> Dict[str, Any]:
    """Trigger PDF complaint generation from chat session."""
    return {
        "status": "triggered",
        "session_id": request.session_id,
        "message": "PDF generation triggered for chat session.",
    }
