# SPDX-License-Identifier: Apache-2.0
"""Deterministic verification checks for local AI proposals.

Checks enforced on every proposal before it can be marked `proposed_verified`:
  1. `no_contradiction`: hard refusal on observed/compliance conflicts.
  2. `closed_set`: proposed value is strictly inside `task["candidates"]`.
  3. `evidence_verbatim`: `evidence_quote` appears verbatim in `task["context_text"]`.
  4. `numbers_grounded`: every multi-digit/decimal number in `rationale` appears in `context_text`.
  5. `elevation_tolerance` / `ordinal_consistency` (T1): level code consistent with elevation sign.
  6. `area_tolerance` (T2): matched room area within 10% tolerance when both areas are known.
"""

from __future__ import annotations

import re
from typing import Any

from .tasks import DISALLOWED_CONFLICT_KINDS

_NUM_RE = re.compile(r"\b\d+(?:[.,]\d+)?\b")


def _norm_ws(text: str) -> str:
    return " ".join(str(text or "").split()).casefold()


def verify_proposal(task: dict[str, Any], raw_response: dict[str, Any]) -> dict[str, Any]:
    """Run all deterministic checks on an LLM proposal and return `{checks, passed, state}`."""
    proposed = raw_response.get("proposed_value")
    quote = str(raw_response.get("evidence_quote") or "").strip()
    rationale = str(raw_response.get("rationale") or "").strip()
    ctx = str(task.get("context_text") or "")
    candidates = list(task.get("candidates") or [])
    qkind = str(task.get("question_kind") or "")

    checks: dict[str, bool] = {}

    # 1. No auto-settling observed conflicts
    checks["no_contradiction"] = qkind not in DISALLOWED_CONFLICT_KINDS

    # 2. Closed candidate set
    checks["closed_set"] = proposed is not None and str(proposed) in {str(c) for c in candidates}

    # 3. Verbatim evidence grounding
    checks["evidence_verbatim"] = bool(quote) and (_norm_ws(quote) in _norm_ws(ctx))

    # 4. Grounded numbers check (anti-hallucination: numbers must come from context or candidate set)
    ctx_nums = set(_NUM_RE.findall(ctx)) | set(_NUM_RE.findall(" ".join(str(c) for c in candidates)))
    rat_nums = set(_NUM_RE.findall(rationale))
    ungrounded = [n for n in (rat_nums - ctx_nums) if len(n) >= 2 or "." in n or "," in n]
    checks["numbers_grounded"] = len(ungrounded) == 0

    # 5. Domain-specific checks
    if task.get("task") == "map_level_label" and checks["closed_set"]:
        elev = task.get("elevation_m")
        code = str(proposed)
        if isinstance(elev, (int, float)) and not isinstance(elev, bool):
            if elev < -0.5 and not code.startswith("B"):
                checks["ordinal_consistency"] = False
            elif elev > 1.0 and code.startswith("B"):
                checks["ordinal_consistency"] = False
            else:
                checks["ordinal_consistency"] = True
        else:
            checks["ordinal_consistency"] = True

    if task.get("task") == "match_room_to_space" and checks["closed_set"]:
        d_area = task.get("drawing_area_m2")
        c_area = (task.get("candidate_areas") or {}).get(str(proposed))
        if isinstance(d_area, (int, float)) and isinstance(c_area, (int, float)) and max(d_area, c_area) > 0:
            rel_diff = abs(float(d_area) - float(c_area)) / max(float(d_area), float(c_area))
            checks["area_tolerance"] = rel_diff <= 0.10
        else:
            checks["area_tolerance"] = True

    all_passed = all(checks.values())
    if not checks["no_contradiction"] or not checks["closed_set"]:
        state = "rejected"
    elif all_passed:
        state = "proposed_verified"
    else:
        state = "proposed_pending"

    return {
        "checks": checks,
        "all_checks_passed": all_passed,
        "state": state,
        "ungrounded_numbers": ungrounded,
    }
