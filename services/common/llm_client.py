import os
import json
import logging
from typing import Optional

logger = logging.getLogger("services.llm_client")

llm_provider = os.getenv("LLM_PROVIDER", "ollama").lower()
hf_token = os.getenv("HF_TOKEN", "")
hf_model = os.getenv("HF_LLM_MODEL", "Qwen/Qwen2.5-1.5B-Instruct")
ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
ollama_model = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
groq_api_key = os.getenv("GROQ_API_KEY", "")
groq_model = os.getenv("GROQ_MODEL", "llama3-70b-8192")

_openai_client = None


def _get_groq_client():
    global _openai_client
    if _openai_client is None and groq_api_key:
        try:
            # pyrefly: ignore [missing-import]
            from groq import Groq
            _openai_client = Groq(api_key=groq_api_key)
        except ImportError:
            logger.warning("groq package not installed, falling back to ollama")
    return _openai_client


async def llm_request(prompt: str, model: str = "", max_tokens: int = 1000, temperature: float = 0.3) -> str:
    if llm_provider == "groq":
        return await _groq_request(prompt, model or groq_model, max_tokens, temperature)
    if llm_provider == "huggingface":
        return await _hf_request(prompt, model or hf_model, max_tokens, temperature)
    return await _ollama_request(prompt, model or ollama_model, max_tokens, temperature)


async def _ollama_request(prompt: str, model: str, max_tokens: int, temperature: float) -> str:
    import httpx
    url = f"{ollama_base_url}/api/generate"
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {
            "num_predict": max_tokens,
            "temperature": temperature,
        },
    }
    timeout = int(os.getenv("OLLAMA_TIMEOUT", "30"))
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data.get("response", "")


async def _hf_request(prompt: str, model: str, max_tokens: int, temperature: float) -> str:
    if not hf_token:
        logger.warning("HF_TOKEN not set, cannot use HuggingFace Inference API")
        return ""
    try:
        from huggingface_hub import InferenceClient
        client = InferenceClient(model, token=hf_token)
        response = client.text_generation(
            prompt,
            max_new_tokens=max_tokens,
            temperature=temperature,
            do_sample=temperature > 0,
        )
        return response or ""
    except Exception as e:
        logger.error(f"HuggingFace request failed: {e}")
        return ""


async def _groq_request(prompt: str, model: str, max_tokens: int, temperature: float) -> str:
    client = _get_groq_client()
    if client is None:
        logger.warning("Groq client not available, falling back to ollama")
        return await _ollama_request(prompt, ollama_model, max_tokens, temperature)

    try:
        chat_completion = client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        return chat_completion.choices[0].message.content or ""
    except Exception as e:
        logger.error(f"Groq request failed: {e}")
        return ""


async def get_llm_status() -> dict:
    return {
        "provider": llm_provider,
        "model": groq_model if llm_provider == "groq" else (hf_model if llm_provider == "huggingface" else ollama_model),
        "status": "ready",
    }

