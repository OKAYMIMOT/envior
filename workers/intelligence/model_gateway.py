"""Phase 9 (v2): Provider-neutral Model Gateway (Ollama + Gemini, fallback, telemetry)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

_REDACT_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
]


def redact_secrets(text: str) -> str:
    """Redact common credential patterns before sending content to any model provider."""
    cleaned = text
    for pat in _REDACT_PATTERNS:
        cleaned = pat.sub("[REDACTED]", cleaned)
    return cleaned


def make_ollama_provider(
    base_url: str | None = None,
    model: str | None = None,
    timeout: int = 30,
) -> Callable[[str], str]:
    """Create a local Ollama HTTP provider callable."""
    url = (base_url or os.environ.get("OLLAMA_HOST", "http://localhost:11434")).rstrip("/")
    mdl = model or os.environ.get("ENVIOR_LOCAL_MODEL", "qwen4")

    def _call(prompt: str) -> str:
        body = json.dumps({"model": mdl, "prompt": prompt, "stream": False}).encode("utf-8")
        req = urllib.request.Request(
            f"{url}/api/generate",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return str(data.get("response", ""))

    return _call


def make_gemini_provider(
    api_key: str | None = None,
    model: str | None = None,
    timeout: int = 30,
) -> Callable[[str], str]:
    """Create a remote Gemini REST API provider callable (zero extra SDK dependencies)."""
    mdl = model or os.environ.get("ENVIOR_GEMINI_MODEL", "gemini-2.5-flash")

    def _call(prompt: str) -> str:
        key = api_key or os.environ.get("GEMINI_API_KEY", "")
        if not key:
            raise RuntimeError("GEMINI_API_KEY is not configured.")
        endpoint = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent"
            f"?key={key}"
        )
        payload = {"contents": [{"parts": [{"text": prompt}]}]}
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        candidates = data.get("candidates", [])
        if not candidates:
            return ""
        parts = candidates[0].get("content", {}).get("parts", [])
        return "".join(str(p.get("text", "")) for p in parts)

    return _call


@dataclass
class ModelGateway:
    """Provider-neutral model router with local-first preference, fallback, budgets, and caching."""

    local_provider: Callable[[str], str] | None = None
    remote_provider: Callable[[str], str] | None = None
    max_prompt_chars: int = 32_000
    _cache: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> ModelGateway:
        """Build a default gateway using local Ollama (if reachable) + Gemini remote fallback."""
        local = make_ollama_provider() if os.environ.get("ENVIOR_DISABLE_LOCAL") != "1" else None
        remote = make_gemini_provider() if os.environ.get("GEMINI_API_KEY") else None
        return cls(local_provider=local, remote_provider=remote)

    def invoke(self, *, task_type: str, prompt: str, prefer_local: bool = True) -> dict[str, Any]:
        """Route a task with secret redaction, budget enforcement, fallback, and caching."""
        if len(prompt) > self.max_prompt_chars:
            raise ValueError(f"Prompt exceeds budget ({len(prompt)} > {self.max_prompt_chars}).")

        sanitized = redact_secrets(prompt)
        cache_key = hashlib.sha256(f"{task_type}:{sanitized}".encode()).hexdigest()
        if cache_key in self._cache:
            return {
                "provider": "cache",
                "cached": True,
                "latency_ms": 0.0,
                "prompt_chars": len(sanitized),
                "output": self._cache[cache_key],
            }

        t0 = time.perf_counter()
        out: str | None = None
        provider = ""
        if prefer_local and self.local_provider is not None:
            try:
                out = self.local_provider(sanitized)
                provider = "local"
            except Exception:
                if self.remote_provider is None:
                    raise
        if out is None:
            if self.remote_provider is not None:
                out = self.remote_provider(sanitized)
                provider = "remote"
            else:
                raise RuntimeError("No model provider configured (fallback exhausted).")

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        self._cache[cache_key] = out
        return {
            "provider": provider,
            "cached": False,
            "latency_ms": latency_ms,
            "prompt_chars": len(sanitized),
            "output": out,
        }
