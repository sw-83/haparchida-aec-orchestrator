# SPDX-License-Identifier: Apache-2.0
"""Pure-stdlib loopback-only OpenAI-compatible client (LM Studio / Ollama / local OpenAI).

Security & data-sovereignty guarantees:
  - Enforces loopback-only endpoints (`127.0.0.1`, `::1`, `localhost`) unconditionally.
  - Bypasses system HTTP/HTTPS proxies (`urllib.request.ProxyHandler({})`).
  - Always requests `temperature: 0` for maximal determinism.
  - Never executes network calls when `backend == "off"`.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
DEFAULT_URLS = {
    "lmstudio": "http://127.0.0.1:1234/v1",
    "ollama": "http://127.0.0.1:11434/v1",
    "openai": "http://127.0.0.1:8000/v1",
}


def require_loopback(url: str) -> str:
    """Validate that `url` points strictly to a local loopback host; raise ValueError otherwise."""
    parsed = urllib.parse.urlparse(str(url or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or host not in LOOPBACK_HOSTS:
        raise ValueError(
            f"Refusing non-loopback LLM URL {url!r}: only 127.0.0.1, ::1, and localhost are permitted."
        )
    return url.rstrip("/")


class _LoopbackRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block HTTP redirects that attempt to leave the loopback host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        require_loopback(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class LocalLlmClient:
    """Minimal loopback-only client for local OpenAI-compatible chat-completions endpoints."""

    def __init__(
        self,
        *,
        backend: str = "lmstudio",
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout_sec: int = 30,
    ) -> None:
        if backend not in DEFAULT_URLS:
            raise ValueError(f"Unsupported local LLM backend: {backend!r}")
        self.backend = backend
        raw_url = base_url or os.environ.get("HAPARCHIDA_AEC_ORCHESTRATOR_LLM_URL") or DEFAULT_URLS[backend]
        self.base_url = require_loopback(raw_url)
        self.model = model or os.environ.get("HAPARCHIDA_AEC_ORCHESTRATOR_LLM_MODEL") or ""
        self.api_key = api_key or os.environ.get("HAPARCHIDA_AEC_ORCHESTRATOR_LLM_API_KEY") or ""
        self.timeout_sec = timeout_sec
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _LoopbackRedirectHandler(),
        )

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def discover_model(self) -> str:
        """Return the configured model or probe `/api/v0/models` (LM Studio) and `/v1/models`."""
        if self.model:
            return self.model
        candidates: list[str] = []
        if self.backend == "lmstudio":
            root = self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url
            candidates.append(f"{root}/api/v0/models")
        candidates.append(f"{self.base_url}/models")

        for url in candidates:
            req = urllib.request.Request(url, headers=self._headers(), method="GET")
            try:
                with self._opener.open(req, timeout=min(self.timeout_sec, 5)) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
            except (urllib.error.URLError, TimeoutError, OSError, ValueError):
                continue
            items = payload.get("data") if isinstance(payload, dict) else None
            if isinstance(items, list):
                # Prefer loaded non-embedding chat models
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    mid = str(item.get("id") or "")
                    if not mid or "embed" in mid.lower():
                        continue
                    if item.get("state") in (None, "loaded"):
                        self.model = mid
                        return mid
        raise RuntimeError(f"No loaded chat model discovered at local endpoint {self.base_url}")

    def chat_json(self, system_prompt: str, user_payload: dict[str, Any]) -> dict[str, Any]:
        """Request a structured JSON object at temperature=0 from the local loopback model."""
        model = self.discover_model()
        body = {
            "model": model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False, sort_keys=True)},
            ],
        }
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        with self._opener.open(req, timeout=self.timeout_sec) as resp:
            raw = json.loads(resp.read().decode("utf-8"))

        choices = raw.get("choices") if isinstance(raw, dict) else None
        if not isinstance(choices, list) or not choices:
            raise ValueError("Local LLM response contained no choices")
        msg = choices[0].get("message") if isinstance(choices[0], dict) else None
        raw_content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(raw_content, str) or not raw_content.strip():
            raise ValueError("Local LLM response contained empty message content")
        content = raw_content.strip()
        # Strip optional markdown code fences around JSON
        if content.startswith("```"):
            lines = content.splitlines()
            if len(lines) >= 3 and lines[-1].strip().startswith("```"):
                content = "\n".join(lines[1:-1]).strip()
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            raise ValueError("Local LLM response must be a JSON object")
        return {"model": model, "response": parsed}
