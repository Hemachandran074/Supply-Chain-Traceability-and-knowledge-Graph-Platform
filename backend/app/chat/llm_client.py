"""Multi-provider LLM adapter supporting Anthropic, Gemini, Groq, OpenAI, and Ollama."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any

import httpx

from .models import ChatLLMOverride


DEFAULT_MODELS: dict[str, str] = {
    "anthropic": "claude-sonnet-4-20250514",
    "gemini": "gemini-2.5-flash",
    "groq": "llama-3.3-70b-versatile",
    "openai": "gpt-4o-mini",
    "ollama": "llama3.1:8b",
}


@dataclass(frozen=True)
class ResolvedLLMConfig:
    """Active LLM backend resolved from UI override, `.env`, or process env."""

    provider: str
    model: str
    api_key: str | None
    base_url: str | None = None


def detect_available_providers() -> list[str]:
    """List providers whose credentials/config exist in the environment."""
    available: list[str] = []
    if os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"):
        available.append("gemini")
    if os.getenv("GROQ_API_KEY"):
        available.append("groq")
    if os.getenv("OPENAI_API_KEY"):
        available.append("openai")
    if os.getenv("ANTHROPIC_API_KEY"):
        available.append("anthropic")
    if os.getenv("OLLAMA_BASE_URL") or os.getenv("OLLAMA_MODEL"):
        available.append("ollama")
    return available


def resolve_llm_config(override: ChatLLMOverride | None = None) -> ResolvedLLMConfig | None:
    """Resolve the active LLM configuration or return None when using schema planner mode."""
    if override and override.provider == "schema_planner":
        return None

    req_provider = (override.provider if override else None) or os.getenv("LLM_PROVIDER", "auto")
    req_provider = req_provider.strip().lower()
    explicit_key = (override.api_key.strip() if override and override.api_key else None) or os.getenv("LLM_API_KEY")
    explicit_model = (override.model.strip() if override and override.model else None) or os.getenv("LLM_MODEL")
    explicit_url = (override.base_url.strip() if override and override.base_url else None) or os.getenv("LLM_BASE_URL")

    if req_provider != "auto":
        key = explicit_key
        if not key:
            key = {
                "gemini": os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"),
                "groq": os.getenv("GROQ_API_KEY"),
                "openai": os.getenv("OPENAI_API_KEY"),
                "anthropic": os.getenv("ANTHROPIC_API_KEY"),
                "ollama": None,
            }.get(req_provider)
        if req_provider != "ollama" and not key:
            return None
        return ResolvedLLMConfig(
            provider=req_provider,
            model=explicit_model or DEFAULT_MODELS.get(req_provider, "gpt-4o-mini"),
            api_key=key,
            base_url=explicit_url or os.getenv("OLLAMA_BASE_URL"),
        )

    # Auto-detect order: Gemini -> Groq -> OpenAI -> Anthropic -> Ollama
    for candidate in ("gemini", "groq", "openai", "anthropic", "ollama"):
        key = {
            "gemini": os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"),
            "groq": os.getenv("GROQ_API_KEY"),
            "openai": os.getenv("OPENAI_API_KEY"),
            "anthropic": os.getenv("ANTHROPIC_API_KEY"),
            "ollama": os.getenv("OLLAMA_BASE_URL") or os.getenv("OLLAMA_MODEL"),
        }.get(candidate)
        if key:
            return ResolvedLLMConfig(
                provider=candidate,
                model=explicit_model or DEFAULT_MODELS[candidate],
                api_key=None if candidate == "ollama" else key,
                base_url=explicit_url or os.getenv("OLLAMA_BASE_URL"),
            )
    return None


class MultiProviderLLMClient:
    """Thin HTTP-based LLM client across Anthropic, Gemini, Groq, OpenAI, and Ollama."""

    def __init__(self, timeout_seconds: float = 35.0) -> None:
        self._timeout = timeout_seconds

    def complete(
        self,
        config: ResolvedLLMConfig,
        *,
        system_prompt: str,
        messages: list[dict[str, str]],
        temperature: float = 0.1,
        max_tokens: int = 1400,
    ) -> str:
        """Run a chat completion synchronously (FastAPI executes sync routes in threadpool)."""
        provider = config.provider.lower()
        if provider == "anthropic":
            return self._call_anthropic(config, system_prompt, messages, temperature, max_tokens)
        if provider == "gemini":
            return self._call_gemini(config, system_prompt, messages, temperature, max_tokens)
        if provider == "groq":
            return self._call_openai_compat(
                base_url=config.base_url or "https://api.groq.com/openai/v1",
                api_key=config.api_key or "",
                model=config.model,
                system_prompt=system_prompt,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        if provider == "openai":
            return self._call_openai_compat(
                base_url=config.base_url or os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1",
                api_key=config.api_key or "",
                model=config.model,
                system_prompt=system_prompt,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        if provider == "ollama":
            return self._call_ollama(config, system_prompt, messages, temperature)
        raise ValueError(f"Unsupported LLM provider: {config.provider}")

    def _call_anthropic(
        self,
        config: ResolvedLLMConfig,
        system_prompt: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
    ) -> str:
        base_url = (config.base_url or os.getenv("ANTHROPIC_BASE_URL") or "https://api.anthropic.com").rstrip("/")
        url = f"{base_url}/v1/messages"
        headers = {
            "x-api-key": config.api_key or "",
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": config.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "system": system_prompt,
            "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
        }
        with httpx.Client(timeout=self._timeout) as client:
            res = client.post(url, headers=headers, json=payload)
            if res.status_code >= 400:
                raise RuntimeError(f"Anthropic API error ({res.status_code}): {res.text[:300]}")
            data = res.json()
        blocks = data.get("content") or []
        return "\n".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text").strip()

    def _call_gemini(
        self,
        config: ResolvedLLMConfig,
        system_prompt: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
    ) -> str:
        base_url = (config.base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        url = f"{base_url}/models/{config.model}:generateContent?key={config.api_key}"
        contents = [
            {
                "role": "model" if m["role"] == "assistant" else "user",
                "parts": [{"text": m["content"]}],
            }
            for m in messages
        ]
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        with httpx.Client(timeout=self._timeout) as client:
            res = client.post(url, json=payload)
            if res.status_code >= 400:
                raise RuntimeError(f"Gemini API error ({res.status_code}): {res.text[:300]}")
            data = res.json()
        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError(f"Gemini returned no candidates: {json.dumps(data)[:300]}")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        return "\n".join(str(p.get("text", "")) for p in parts if "text" in p).strip()

    def _call_openai_compat(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        system_prompt: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
    ) -> str:
        url = f"{base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system_prompt}, *messages],
        }
        with httpx.Client(timeout=self._timeout) as client:
            res = client.post(url, headers=headers, json=payload)
            if res.status_code >= 400:
                raise RuntimeError(f"LLM API error ({res.status_code}): {res.text[:300]}")
            data = res.json()
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"LLM returned no choices: {json.dumps(data)[:300]}")
        return str((choices[0].get("message") or {}).get("content") or "").strip()

    def _call_ollama(
        self,
        config: ResolvedLLMConfig,
        system_prompt: str,
        messages: list[dict[str, str]],
        temperature: float,
    ) -> str:
        base_url = (config.base_url or os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434").rstrip("/")
        url = f"{base_url}/api/chat"
        payload = {
            "model": config.model,
            "stream": False,
            "options": {"temperature": temperature},
            "messages": [{"role": "system", "content": system_prompt}, *messages],
        }
        with httpx.Client(timeout=self._timeout) as client:
            res = client.post(url, json=payload)
            if res.status_code >= 400:
                raise RuntimeError(f"Ollama API error ({res.status_code}): {res.text[:300]}")
            data = res.json()
        return str((data.get("message") or {}).get("content") or "").strip()
