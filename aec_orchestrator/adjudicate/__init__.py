# SPDX-License-Identifier: Apache-2.0
"""Opt-in local AI adjudication (Tasks T1, T2, T4; deterministic verification, append-only proposals.jsonl)."""

from .runner import PROPOSALS_FILE, load_proposals, run_adjudication
from .tasks import build_tasks
from .verify import verify_proposal

__all__ = ["PROPOSALS_FILE", "build_tasks", "load_proposals", "run_adjudication", "verify_proposal"]
