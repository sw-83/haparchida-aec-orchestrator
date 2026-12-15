# SPDX-License-Identifier: Apache-2.0
"""Clean Apache-2.0 loopback-only local LLM client for opt-in adjudication."""

from .client import DEFAULT_URLS, LocalLlmClient, require_loopback

__all__ = ["DEFAULT_URLS", "LocalLlmClient", "require_loopback"]
