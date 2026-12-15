# SPDX-License-Identifier: Apache-2.0
"""Read-only monitor for a haparchida project workspace.

It reads what the converters already wrote (no cards or registry needed),
turns their flags into open questions for the user, keeps the user's
decisions in an append-only log, and renders one dashboard.

Standard library only. The MCP server in `aec_orchestrator.mcp_server`
(optional extra `mcp`) serves the same data to agents.
"""

from __future__ import annotations

from .collect import Workspace, collect_series
from .decisions import load_decisions, record_decision
from .questions import build_questions
from .snapshot import build_snapshot, record_history

__all__ = [
    "Workspace",
    "build_questions",
    "build_snapshot",
    "collect_series",
    "load_decisions",
    "record_decision",
    "record_history",
]
