"""Plain HTTP calls to Gemini, Groq or a local Ollama, tried in the configured order."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass

import httpx

from app.config import Settings, get_settings

log = logging.getLogger(__name__)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
# Longest we will sit on a rate-limit response when no other provider is left.
MAX_RATE_LIMIT_WAIT = 20.0


@dataclass
class Completion:
    text: str
    provider: str
    model: str


class LLMUnavailable(Exception):
    pass


class LLMClient:
    def __init__(self, settings: Settings | None = None, transport: httpx.BaseTransport | None = None):
        self.settings = settings or get_settings()
        self.transport = transport

    def providers(self) -> list[tuple[str, str]]:
        """Configured (provider, model) pairs, in priority order."""
        s = self.settings
        available = {
            "gemini": s.gemini_model if s.gemini_api_key else None,
            "groq": s.groq_model if s.groq_api_key else None,
            "ollama": s.ollama_model if s.ollama_base_url and s.ollama_model else None,
        }
        names = [n.strip().lower() for n in s.llm_providers.split(",") if n.strip()]
        return [(name, available[name]) for name in names if available.get(name)]

    def complete(self, system: str, prompt: str, max_tokens: int = 2048, temperature: float = 0.0) -> Completion:
        providers = self.providers()
        if not providers:
            raise LLMUnavailable(
                "No language model is configured. Add GEMINI_API_KEY or GROQ_API_KEY to .env, or enable Ollama."
            )
        failures = []
        for index, (name, model) in enumerate(providers):
            is_last = index == len(providers) - 1
            for attempt in (1, 2):
                try:
                    text = getattr(self, f"_{name}")(model, system, prompt, max_tokens, temperature)
                    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
                    if not text:
                        raise LLMUnavailable("empty reply")
                    return Completion(text, name, model)
                except httpx.HTTPStatusError as exc:
                    status = exc.response.status_code
                    if status == 429 and is_last and attempt == 1:
                        wait = _retry_after(exc.response)
                        if wait <= MAX_RATE_LIMIT_WAIT:
                            time.sleep(wait)
                            continue
                    reason = "rate limit reached" if status == 429 else f"HTTP {status}"
                except httpx.TimeoutException:
                    reason = "timed out"
                except httpx.HTTPError:
                    reason = "could not connect"
                except (KeyError, IndexError, ValueError, LLMUnavailable):
                    reason = "returned no usable text"
                log.warning("LLM provider %s failed: %s", name, reason)
                failures.append(f"{name}: {reason}")
                break
        raise LLMUnavailable("The language model is unavailable (" + "; ".join(failures) + ").")

    def _post(self, url: str, payload: dict, headers: dict | None = None) -> dict:
        with httpx.Client(timeout=self.settings.llm_timeout_seconds, transport=self.transport) as client:
            response = client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            return response.json()

    def _gemini(self, model: str, system: str, prompt: str, max_tokens: int, temperature: float) -> str:
        # Temperature is left at Gemini's default, which its reasoning models are tuned for.
        data = self._post(
            GEMINI_URL.format(model=model),
            {
                "system_instruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                # Thinking tokens count against this limit, so leave generous room.
                "generationConfig": {"maxOutputTokens": max_tokens * 2},
            },
            # A header, not a query parameter, keeps the key out of URLs and logs.
            {"x-goog-api-key": self.settings.gemini_api_key},
        )
        parts = data["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts if not p.get("thought"))

    def _groq(self, model: str, system: str, prompt: str, max_tokens: int, temperature: float) -> str:
        payload = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "temperature": temperature,
            "max_completion_tokens": max_tokens,
        }
        if model.startswith("openai/gpt-oss"):
            payload["reasoning_effort"] = "low"
        data = self._post(GROQ_URL, payload, {"Authorization": f"Bearer {self.settings.groq_api_key}"})
        return data["choices"][0]["message"]["content"] or ""

    def _ollama(self, model: str, system: str, prompt: str, max_tokens: int, temperature: float) -> str:
        data = self._post(
            f"{self.settings.ollama_base_url.rstrip('/')}/api/chat",
            {
                "model": model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                "stream": False,
                "keep_alive": "15m",
                "options": {"temperature": temperature, "num_ctx": 8192, "num_predict": max_tokens},
            },
        )
        return data["message"]["content"]


def _retry_after(response: httpx.Response) -> float:
    try:
        return max(float(response.headers.get("retry-after", "")), 1.0)
    except ValueError:
        return 10.0
