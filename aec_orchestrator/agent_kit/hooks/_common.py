# SPDX-License-Identifier: Apache-2.0
"""Shared stdlib helpers for vendor-neutral haparchida lifecycle hooks."""

from __future__ import annotations

import json
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from ...contract import card_check

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})

EXIT_ALLOW = 0
EXIT_DENY = 2
EXIT_ASK = 3

DECISION_EXIT = {
    "allow": EXIT_ALLOW,
    "deny": EXIT_DENY,
    "ask": EXIT_ASK,
}

_EMAIL_RE = re.compile(r"[\w.%+-]+@[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}")  # also names and domains with umlauts


def is_loopback_url(url: str) -> tuple[bool, str]:
    """Return (ok, reason) verifying that `url` uses http(s) on a loopback host only."""
    raw = (url or "").strip()
    if not raw:
        return False, "LLM URL is empty"
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"}:
        return False, f"unsupported URL scheme {parsed.scheme!r}; only http/https on loopback are allowed"
    if parsed.username or parsed.password:
        return False, "URL credentials in authority are not allowed"
    host = (parsed.hostname or "").lower()
    if host not in LOOPBACK_HOSTS:
        return False, f"non-loopback host {host!r} refused; only 127.0.0.1, ::1, and localhost are allowed"
    return True, f"loopback host {host} allowed"


def detect_privacy_leaks(text: str) -> list[str]:
    """Detect absolute or personal file paths (the contract kit's rule) and e-mail addresses in text or JSON."""
    leaks: list[str] = []
    if not text:
        return leaks
    if card_check.has_local_path(text) or card_check.has_local_path(text.replace("\\\\", "\\")):
        leaks.append("contains an absolute file path")
    if _EMAIL_RE.search(text):
        leaks.append("contains an email address")
    return leaks


STDIN_WAIT_SECONDS = 0.5
STDIN_WAIT_ENV = "HAPARCHIDA_HOOK_STDIN_WAIT"
STDIN_WAIT_MAX_SECONDS = 60.0


def stdin_wait_seconds() -> float:
    """How long a hook waits for a payload on stdin: `HAPARCHIDA_HOOK_STDIN_WAIT` (seconds, 0-60), else 0.5."""
    raw = os.environ.get(STDIN_WAIT_ENV, "").strip()
    try:
        value = float(raw) if raw else STDIN_WAIT_SECONDS
    except ValueError:
        return STDIN_WAIT_SECONDS
    if value != value:  # NaN
        return STDIN_WAIT_SECONDS
    return min(max(value, 0.0), STDIN_WAIT_MAX_SECONDS)


def cli_context_given(args: Any, ignore: tuple[str, ...] = ("text", "self_test")) -> bool:
    """True when the hook got its context from command-line flags (CLI mode)."""
    return any(v not in (None, False, "") for k, v in vars(args).items() if k not in ignore)


STDIN_IDLE_SECONDS = 1.0  # after the first bytes: give up when no more data comes for this long
STDIN_READ_MAX_SECONDS = 10.0  # after the first bytes: never read for longer than this
_STDIN_CHUNK = 65536


def _chunk_reader(fd: int) -> Callable[[float], bytes | None]:
    """`next_chunk(timeout)`: bytes read, b"" at end of input, or None when nothing came within `timeout`."""
    if os.name != "nt":
        import select

        def next_chunk(timeout: float) -> bytes | None:
            ready, _, _ = select.select([fd], [], [], max(timeout, 0.0))
            return os.read(fd, _STDIN_CHUNK) if ready else None

        return next_chunk

    # Windows: select() does not support pipes, so a daemon thread does the blocking reads.
    # If the runtime never closes stdin, the thread stays blocked and ends with the process.
    chunks: queue.Queue[bytes] = queue.Queue()

    def pump() -> None:
        try:
            while True:
                data = os.read(fd, _STDIN_CHUNK)
                chunks.put(data)
                if not data:
                    return
        except OSError:
            chunks.put(b"")

    threading.Thread(target=pump, name="hook-stdin", daemon=True).start()

    def next_chunk(timeout: float) -> bytes | None:
        try:
            return chunks.get(timeout=max(timeout, 0.0))
        except queue.Empty:
            return None

    return next_chunk


def _is_json_object(data: bytes) -> bool:
    try:
        return isinstance(json.loads(data.decode("utf-8")), dict)
    except (UnicodeDecodeError, ValueError):
        return False


def _read_stdin_text(first_wait: float | None = None) -> str:
    """Read stdin with a deadline, so a hook never hangs on a stdin that stays open.

    Waits `first_wait` seconds (default: `stdin_wait_seconds()`) for the first bytes. After that it stops at end of
    input, as soon as the bytes form a complete JSON object, after `STDIN_IDLE_SECONDS` without new data, or after
    `STDIN_READ_MAX_SECONDS` in total. Whatever was read by then is returned.
    """
    if first_wait is None:
        first_wait = stdin_wait_seconds()
    try:
        fd = sys.stdin.fileno()
    except (OSError, ValueError, AttributeError):
        return sys.stdin.read()  # an in-memory stream (no file descriptor) cannot block
    next_chunk = _chunk_reader(fd)
    data = b""
    wait = first_wait
    deadline: float | None = None
    while True:
        if deadline is not None:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            wait = min(max(first_wait, STDIN_IDLE_SECONDS), left)
        try:
            chunk = next_chunk(wait)
        except (OSError, ValueError):
            break
        if not chunk:  # None: nothing came in time; b"": end of input
            break
        if deadline is None:
            deadline = time.monotonic() + STDIN_READ_MAX_SECONDS
        data += chunk
        if _is_json_object(data):
            break
    return data.decode("utf-8", errors="replace")


def read_stdin_payload(*, cli_mode: bool = False) -> dict[str, Any]:
    """Read an optional JSON object from stdin when non-interactive.

    In CLI mode (context given as flags) stdin is not read at all. Otherwise stdin is read with a deadline: a stdin
    that stays open without data, or stays open after the payload (as some agent runtimes leave it), never blocks.
    """
    if cli_mode or sys.stdin is None or sys.stdin.isatty():
        return {}
    raw = _read_stdin_text().strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON payload on stdin: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("stdin hook payload must be a JSON object")
    return data


def normalize_path_str(raw: str | Path | None) -> str:
    """Normalize slashes for cross-platform pattern matching without resolving symlinks."""
    if raw is None:
        return ""
    return str(raw).replace("\\", "/")


def emit_hook_result(result: dict[str, Any], *, as_json: bool = True) -> int:
    """Print hook result and return the matching exit code."""
    if as_json:
        print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        decision = str(result.get("decision", "allow")).upper()
        rule_id = result.get("rule_id", "HAP-OK")
        reason = result.get("reason", "")
        print(f"[{decision}] {rule_id}: {reason}")
    return DECISION_EXIT.get(str(result.get("decision", "allow")), EXIT_ALLOW)
