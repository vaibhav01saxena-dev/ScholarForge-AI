import asyncio
from dataclasses import dataclass
from typing import Literal

import httpx

from app.core.config import settings

AIProvider = Literal["gemini", "openai"]


class LLMError(Exception):
    """Base exception for LLM provider failures."""


class LLMConfigurationError(LLMError):
    """Raised when no API key is configured for the selected provider."""


class LLMRateLimitError(LLMError):
    """Raised when the AI provider returns HTTP 429 rate limit."""


class LLMTimeoutError(LLMError):
    """Raised when the AI provider request times out."""


class LLMProviderError(LLMError):
    """Raised when the AI provider returns an unexpected error."""


@dataclass
class LLMResponse:
    text: str
    provider: AIProvider
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


def get_ai_status() -> dict[str, object]:
    return {
        "default_provider": settings.ai_provider,
        "gemini": {
            "configured": bool(settings.gemini_api_key.strip()),
            "model": settings.gemini_model,
        },
        "openai": {
            "configured": bool(settings.openai_api_key.strip()),
            "model": settings.openai_model,
        },
    }


def resolve_provider(requested: str | None = None) -> AIProvider:
    choice = (requested or settings.ai_provider or "gemini").strip().lower()
    if choice == "auto":
        if settings.gemini_api_key.strip():
            return "gemini"
        if settings.openai_api_key.strip():
            return "openai"
        raise LLMConfigurationError(
            "No AI provider API key is configured. Set GEMINI_API_KEY or OPENAI_API_KEY in backend/.env."
        )
    if choice not in {"gemini", "openai"}:
        raise LLMConfigurationError(f"Unsupported AI provider '{choice}'. Use 'gemini' or 'openai'.")
    return choice  # type: ignore[return-value]


async def generate_text(
    *,
    system_prompt: str,
    user_prompt: str,
    provider: str | None = None,
    temperature: float = 0.4,
    max_tokens: int = 1800,
) -> LLMResponse:
    """Call Gemini or OpenAI REST APIs with timeout, rate-limit, and token tracking."""
    chosen = resolve_provider(provider)
    if chosen == "gemini":
        return await _call_gemini(system_prompt, user_prompt, temperature, max_tokens)
    return await _call_openai(system_prompt, user_prompt, temperature, max_tokens)


async def _call_gemini(
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    max_tokens: int,
) -> LLMResponse:
    api_key = settings.gemini_api_key.strip()
    if not api_key:
        raise LLMConfigurationError(
            "GEMINI_API_KEY is not configured on the server."
        )

    model = settings.gemini_model.strip() or "gemini-2.5-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        },
    }

    resp = None
    for attempt in range(2):
        try:
            async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as client:
                resp = await client.post(
                    url,
                    params={"key": api_key},
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            if attempt == 0:
                await asyncio.sleep(1.5)
                continue
            raise LLMTimeoutError("Gemini request timed out.") from exc
        except httpx.HTTPError as exc:
            raise LLMProviderError(f"Gemini network error: {exc}") from exc

        if resp.status_code == 503 and attempt == 0:
            await asyncio.sleep(1.5)
            continue
        break

    assert resp is not None
    if resp.status_code == 429:
        raise LLMRateLimitError("Gemini rate limit exceeded (HTTP 429). Retry shortly.")
    if resp.status_code >= 400:
        raise LLMProviderError(f"Gemini API error ({resp.status_code}): {resp.text[:240]}")

    data = resp.json()
    candidates = data.get("candidates") or []
    parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
    text = "".join(str(p.get("text", "")) for p in parts).strip()
    if not text:
        raise LLMProviderError("Gemini returned an empty response.")

    usage = data.get("usageMetadata") or {}
    prompt_tok = int(usage.get("promptTokenCount") or 0)
    comp_tok = int(usage.get("candidatesTokenCount") or 0)
    total_tok = int(usage.get("totalTokenCount") or (prompt_tok + comp_tok))
    return LLMResponse(
        text=text,
        provider="gemini",
        model=model,
        prompt_tokens=prompt_tok,
        completion_tokens=comp_tok,
        total_tokens=total_tok,
    )


async def _call_openai(
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    max_tokens: int,
) -> LLMResponse:
    api_key = settings.openai_api_key.strip()
    if not api_key:
        raise LLMConfigurationError(
            "OPENAI_API_KEY is not configured on the server."
        )

    model = settings.openai_model.strip() or "gpt-4o-mini"
    url = "https://api.openai.com/v1/chat/completions"
    payload = {
        "model": model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }

    try:
        async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as client:
            resp = await client.post(
                url,
                headers={"Authorization": f"Bearer {api_key}"},
                json=payload,
            )
    except httpx.TimeoutException as exc:
        raise LLMTimeoutError("OpenAI request timed out.") from exc
    except httpx.HTTPError as exc:
        raise LLMProviderError(f"OpenAI network error: {exc}") from exc

    if resp.status_code == 429:
        raise LLMRateLimitError("OpenAI rate limit exceeded (HTTP 429). Retry shortly.")
    if resp.status_code >= 400:
        raise LLMProviderError(f"OpenAI API error ({resp.status_code}): {resp.text[:240]}")

    data = resp.json()
    choices = data.get("choices") or []
    text = str(((choices[0].get("message") or {}).get("content")) or "").strip() if choices else ""
    if not text:
        raise LLMProviderError("OpenAI returned an empty response.")

    usage = data.get("usage") or {}
    prompt_tok = int(usage.get("prompt_tokens") or 0)
    comp_tok = int(usage.get("completion_tokens") or 0)
    total_tok = int(usage.get("total_tokens") or (prompt_tok + comp_tok))
    return LLMResponse(
        text=text,
        provider="openai",
        model=model,
        prompt_tokens=prompt_tok,
        completion_tokens=comp_tok,
        total_tokens=total_tok,
    )
