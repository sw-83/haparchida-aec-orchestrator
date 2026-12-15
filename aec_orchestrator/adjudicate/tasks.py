# SPDX-License-Identifier: Apache-2.0
"""Bounded adjudication task builders (T1, T2, T4) over unresolved items in a registry.

Strictly excludes observed-value conflicts (`registry_conflict`, `georeferencing_mismatch`,
`validation_failure`, `changed_content`): AI may NEVER auto-settle conflicts (CARD_SPEC rule 7).
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from ..contract import card_check

SYSTEM_PROMPT = (
    "You are a local AEC metadata adjudication assistant. Return ONLY a JSON object with keys: "
    '"proposed_value" (must be strictly one of the provided candidates, or null if uncertain), '
    '"evidence_quote" (an exact verbatim substring taken from context_text), '
    '"rationale" (brief factual explanation referencing only provided numbers and evidence). '
    "Never invent values, never resolve conflicts between observed sources."
)
PROMPT_HASH = hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:16]

DISALLOWED_CONFLICT_KINDS = frozenset({
    "registry_conflict",
    "conflict",
    "georeferencing_mismatch",
    "validation_failure",
    "changed_content",
})


def _input_sha(payload: dict[str, Any]) -> str:
    canon = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


_SAFE_SKIP_STATES = frozenset({"agreed", "decided", "single_source", "conflict", "proposed_verified"})


_MAX_ROOM_CANDIDATES = 15


def _room_candidates(number: Any, area: Any, ifc_spaces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The model rooms that fit a drawing room best, on any level: same number first, then the nearest area."""

    def is_number(value: Any) -> bool:
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    def rank(space: dict[str, Any]) -> tuple[bool, float, str]:
        res = space.get("resolved") or {}
        other = (res.get("space.area_m2") or {}).get("value")
        gap = abs(area - other) if is_number(area) and is_number(other) else math.inf
        return str((res.get("space.number") or {}).get("value")) != str(number), gap, str(space["key"])

    return sorted(ifc_spaces, key=rank)[:_MAX_ROOM_CANDIDATES]


def build_tasks(registry: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract deterministic bounded adjudication tasks (T1, T2, T4) from `registry`."""
    tasks: list[dict[str, Any]] = []
    entities = registry.get("entities") or []
    questions = registry.get("open_questions") or []

    # Never propose on entities/keys that already have an observed conflict question.
    conflicted_keys: set[tuple[str, str]] = set()
    conflicted_storeys: set[str] = set()
    for q in questions:
        qkind = str(q.get("kind") or "")
        subj = str(q.get("subject") or q.get("source") or "")
        if qkind == "storey_level" and subj:
            conflicted_storeys.add(subj)
        if qkind in DISALLOWED_CONFLICT_KINDS and subj and q.get("key"):
            conflicted_keys.add((subj, str(q["key"])))

    # T1: map_level_label — ambiguous storey levels (never on observed conflicts)
    for ent in entities:
        if ent.get("type") != "storey":
            continue
        if ent["key"] in conflicted_storeys or (ent["key"], "level_code") in conflicted_keys:
            continue
        res = ent.get("resolved") or {}
        if "level_code" in res and res["level_code"].get("state") in _SAFE_SKIP_STATES:
            continue
        # Only adjudicate storeys whose canonical key did not already resolve to a level code.
        if not str(ent["key"]).startswith("storey:gid:"):
            continue
        sname = (res.get("storey.name") or {}).get("value") or ""
        elev = (res.get("storey.elevation_m") or {}).get("value")
        if not sname:
            continue
        candidates = ["B2", "B1", "00", "01", "02", "03", "04", "05", "RF", "M1"]
        ctx_text = f"Storey key={ent['key']} name={sname!r} elevation_m={elev}"
        payload = {
            "task": "map_level_label",
            "target": ent["key"],
            "candidates": candidates,
            "context_text": ctx_text,
            "elevation_m": elev,
        }
        tasks.append({**payload, "input_sha256": _input_sha(payload), "question_kind": "ambiguous_level"})

    # T2: match_room_to_space — unmatched drawing space vs IFC space candidates
    ifc_spaces = [
        e for e in entities
        if e.get("type") == "space" and (e.get("resolved") or {}).get("space.global_id")
    ]
    for ent in entities:
        if ent.get("type") != "space":
            continue
        res = ent.get("resolved") or {}
        if res.get("space.global_id"):
            continue
        num = (res.get("space.number") or {}).get("value")
        area = (res.get("space.area_m2") or {}).get("value")
        if not num or not ifc_spaces:
            continue
        rooms = _room_candidates(num, area, ifc_spaces)
        cand_keys = [s["key"] for s in rooms]
        ctx_lines = [
            f"Drawing space {ent['key']} number={num} area_m2={area}",
            "The level code before the slash may differ between drawing and model; compare number and area.",
        ]
        for s in rooms:
            sr = s.get("resolved") or {}
            ctx_lines.append(
                f"IFC candidate {s['key']} number={(sr.get('space.number') or {}).get('value')} "
                f"area_m2={(sr.get('space.area_m2') or {}).get('value')}"
            )
        payload = {
            "task": "match_room_to_space",
            "target": ent["key"],
            "candidates": cand_keys,
            "context_text": "\n".join(ctx_lines),
            "drawing_area_m2": area,
            "candidate_areas": {
                s["key"]: (s.get("resolved") or {}).get("space.area_m2", {}).get("value")
                for s in rooms
            },
        }
        tasks.append({**payload, "input_sha256": _input_sha(payload), "question_kind": "unmatched_space"})

    # T4: infer_discipline — container missing discipline (never on observed conflicts)
    disciplines = list(card_check.vocab()["discipline"]["enum"])
    for ent in entities:
        if ent.get("type") != "container":
            continue
        if (ent["key"], "discipline") in conflicted_keys:
            continue
        res = ent.get("resolved") or {}
        if "discipline" in res and (
            res["discipline"].get("value") or res["discipline"].get("state") in _SAFE_SKIP_STATES
        ):
            continue
        title = (res.get("title") or {}).get("value") or ""
        cid = (res.get("container_id") or {}).get("value") or ent["key"]
        ctx_text = f"Container {cid} title={title!r}"
        payload = {
            "task": "infer_discipline",
            "target": ent["key"],
            "candidates": disciplines,
            "context_text": ctx_text,
        }
        tasks.append({**payload, "input_sha256": _input_sha(payload), "question_kind": "missing_discipline"})

    tasks.sort(key=lambda t: (t["task"], t["target"], t["input_sha256"]))
    return tasks
