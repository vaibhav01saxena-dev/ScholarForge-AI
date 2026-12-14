import asyncio
from dataclasses import dataclass
import time
from typing import Literal

import httpx

from app.core.config import settings

AIProvider = Literal["gemini", "openai"]

_PROVIDER_COOLDOWN_UNTIL: dict[str, float] = {}


def reset_provider_cooldowns() -> None:
    _PROVIDER_COOLDOWN_UNTIL.clear()


def _check_cooldown(provider: str) -> None:
    until = _PROVIDER_COOLDOWN_UNTIL.get(provider, 0.0)
    now = time.monotonic()
    if until > now:
        wait_s = max(1, int(until - now))
        raise LLMRateLimitError(
            f"{provider.capitalize()} rate limit cooldown active. Retry in {wait_s}s."
        )


def _set_cooldown(provider: str, retry_after_header: str | None) -> None:
    delay = 15.0
    if retry_after_header and retry_after_header.strip().isdigit():
        delay = max(1.0, min(120.0, float(retry_after_header.strip())))
    _PROVIDER_COOLDOWN_UNTIL[provider] = time.monotonic() + delay


class LLMError(Exception):
    """Base exception for LLM provider failures."""

    def __init__(
        self,
        message: str = "",
        *,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
    ) -> None:
        super().__init__(message)
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.total_tokens = total_tokens or (prompt_tokens + completion_tokens)


class LLMConfigurationError(LLMError):
    """Raised when no API key is configured for the selected provider."""


class LLMAuthError(LLMError):
    """Raised when the provider rejects credentials (HTTP 401/403)."""


class LLMRateLimitError(LLMError):
    """Raised when the AI provider returns HTTP 429 rate limit."""


class LLMTimeoutError(LLMError):
    """Raised when the AI provider request times out."""


class LLMTruncatedError(LLMError):
    """Raised when the AI provider stops due to max output token length."""


class LLMContentFilterError(LLMError):
    """Raised when the AI provider blocks output due to safety/content filters."""


class LLMProviderError(LLMError):
    """Raised when the AI provider returns an unexpected error or malformed payload."""


@dataclass
class LLMResponse:
    text: str
    provider: AIProvider
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    finish_reason: str = "stop"
    truncated: bool = False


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


def validate_provider_ready(requested: str | None = None) -> AIProvider:
    """Validate selected provider and credential presence before charging quotas."""
    chosen = resolve_provider(requested)
    if chosen == "gemini" and not settings.gemini_api_key.strip():
        raise LLMConfigurationError("GEMINI_API_KEY is not configured on the server.")
    if chosen == "openai" and not settings.openai_api_key.strip():
        raise LLMConfigurationError("OPENAI_API_KEY is not configured on the server.")
    return chosen


async def generate_text(
    *,
    system_prompt: str,
    user_prompt: str,
    provider: str | None = None,
    temperature: float = 0.4,
    max_tokens: int = 1800,
    allow_truncated: bool = False,
) -> LLMResponse:
    """Call Gemini or OpenAI REST APIs with timeout, rate-limit, finish-reason, and token tracking."""
    chosen = validate_provider_ready(provider)
    _check_cooldown(chosen)
    if chosen == "gemini":
        return await _call_gemini(
            system_prompt, user_prompt, temperature, max_tokens, allow_truncated=allow_truncated
        )
    return await _call_openai(
        system_prompt, user_prompt, temperature, max_tokens, allow_truncated=allow_truncated
    )


async def _call_gemini(
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    max_tokens: int,
    *,
    allow_truncated: bool = False,
) -> LLMResponse:
    api_key = settings.gemini_api_key.strip()
    if not api_key:
        raise LLMConfigurationError(
            "GEMINI_API_KEY is not configured on the server."
        )

    model = settings.gemini_model.strip() or "gemini-3.5-flash-lite"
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
        except httpx.HTTPError:
            raise LLMProviderError("Gemini network error while contacting upstream API.") from None

        if resp.status_code == 503 and attempt == 0:
            await asyncio.sleep(1.5)
            continue
        break

    assert resp is not None
    if resp.status_code in (401, 403):
        raise LLMAuthError("Gemini rejected the configured API key.")
    if resp.status_code == 429:
        _set_cooldown("gemini", resp.headers.get("Retry-After"))
        raise LLMRateLimitError("Gemini rate limit exceeded (HTTP 429). Retry shortly.")
    if resp.status_code >= 400:
        raise LLMProviderError(f"Gemini API error ({resp.status_code}).")

    try:
        data = resp.json()
    except ValueError as exc:
        raise LLMProviderError("Gemini returned malformed JSON.") from exc
    if not isinstance(data, dict):
        raise LLMProviderError("Gemini returned an unexpected payload.")

    usage = data.get("usageMetadata") or {}
    prompt_tok = int(usage.get("promptTokenCount") or 0)
    comp_tok = int(usage.get("candidatesTokenCount") or 0)
    total_tok = int(usage.get("totalTokenCount") or (prompt_tok + comp_tok))
    candidates = data.get("candidates") or []
    cand = candidates[0] if candidates and isinstance(candidates[0], dict) else {}
    finish_reason = str(cand.get("finishReason") or "STOP").upper()
    if finish_reason in {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"}:
        raise LLMContentFilterError(
            f"Gemini blocked output ({finish_reason}).",
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            total_tokens=total_tok,
        )
    parts = ((cand.get("content") or {}).get("parts") or []) if cand else []
    text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict)).strip()
    if not text:
        raise LLMProviderError("Gemini returned an empty response.")
    truncated = finish_reason == "MAX_TOKENS"
    if truncated and not allow_truncated:
        raise LLMTruncatedError(
            "Gemini response was truncated at the output token limit.",
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            total_tokens=total_tok,
        )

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
        finish_reason=finish_reason,
        truncated=truncated,
    )


async def _call_openai(
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    max_tokens: int,
    *,
    allow_truncated: bool = False,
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
    except httpx.HTTPError:
        raise LLMProviderError("OpenAI network error while contacting upstream API.") from None

    if resp.status_code in (401, 403):
        raise LLMAuthError("OpenAI rejected the configured API key.")
    if resp.status_code == 429:
        _set_cooldown("openai", resp.headers.get("Retry-After"))
        raise LLMRateLimitError("OpenAI rate limit exceeded (HTTP 429). Retry shortly.")
    if resp.status_code >= 400:
        raise LLMProviderError(f"OpenAI API error ({resp.status_code}).")

    try:
        data = resp.json()
    except ValueError as exc:
        raise LLMProviderError("OpenAI returned malformed JSON.") from exc
    if not isinstance(data, dict):
        raise LLMProviderError("OpenAI returned an unexpected payload.")

    usage = data.get("usage") or {}
    prompt_tok = int(usage.get("prompt_tokens") or 0)
    comp_tok = int(usage.get("completion_tokens") or 0)
    total_tok = int(usage.get("total_tokens") or (prompt_tok + comp_tok))
    choices = data.get("choices") or []
    choice0 = choices[0] if choices and isinstance(choices[0], dict) else {}
    finish_reason = str(choice0.get("finish_reason") or "stop").lower()
    if finish_reason == "content_filter":
        raise LLMContentFilterError(
            "OpenAI blocked output due to content filter.",
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            total_tokens=total_tok,
        )
    text = str(((choice0.get("message") or {}).get("content")) or "").strip() if choice0 else ""
    if not text:
        raise LLMProviderError("OpenAI returned an empty response.")
    truncated = finish_reason == "length"
    if truncated and not allow_truncated:
        raise LLMTruncatedError(
            "OpenAI response was truncated at the output token limit.",
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            total_tokens=total_tok,
        )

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
        finish_reason=finish_reason,
        truncated=truncated,
    )
