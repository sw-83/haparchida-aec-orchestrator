# SPDX-License-Identifier: Apache-2.0
"""Cross-process advisory lock (`_orchestrator/.sync.lock`) protecting `sync` and `decide`."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

try:
    import fcntl
except ImportError:  # Windows fallback
    fcntl = None  # type: ignore[assignment]


@contextmanager
def workspace_lock(ws: Any) -> Iterator[Path]:
    """Acquire an exclusive advisory lock on `_orchestrator/.sync.lock` for the duration of a mutation."""
    lock_path = ws.orchestrator_dir / ".sync.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as fh:
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield lock_path
        finally:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
