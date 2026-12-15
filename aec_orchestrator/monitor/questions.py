# SPDX-License-Identifier: Apache-2.0
"""Open questions: the points the converters could not settle and that wait for the user.

A question is built from a collector flag. Its ID is stable while the
underlying values stay the same:

    Q-<first 8 hex of sha256(kind | source | key | values)>

When the source changes (other values, or the flag disappears), the question
gets a new ID or vanishes; decisions on the old ID are then shown as
`superseded`. Nothing here writes to disk.
"""

from __future__ import annotations

import hashlib
import json
import shlex
from typing import Any

QUESTION_SCHEMA = "haparchida.question/1"
SEVERITY_RANK = {"error": 0, "warning": 1, "info": 2}
CUSTOM = "custom"
DISMISS = "dismiss"


def question_id(kind: str, source: str, key: str, values: list[dict[str, Any]]) -> str:
    payload = json.dumps(
        [kind, source, key, sorted(str(v.get("value", "")) for v in values)],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return "Q-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:8]


def answer_options(flag: dict[str, Any]) -> list[dict[str, Any]]:
    """Each conflicting value (when there are two or more), the flag's own options, then custom and dismiss."""
    options: list[dict[str, Any]] = []
    seen: set[str] = set()
    values = [v for v in flag.get("values") or [] if str(v.get("value", "")).strip()]
    if flag.get("values_are_choices", True) and len({str(v["value"]) for v in values}) >= 2:
        for v in values:
            val = str(v["value"])
            if val in seen:
                continue
            seen.add(val)
            options.append({"value": val, "label": f"{v.get('label', 'Value')}: {val}", "kind": "value"})
    for opt in flag.get("options") or []:
        val = str(opt.get("value", ""))
        if not val or val in seen:
            continue
        seen.add(val)
        options.append({"value": val, "label": str(opt.get("label") or val), "kind": "option"})
    options.append({"value": CUSTOM, "label": "Enter your own value", "kind": "custom"})
    options.append({"value": DISMISS, "label": "Dismiss (not relevant)", "kind": "dismiss"})
    return options


def decide_command(qid: str, *, value: str | None = None) -> str:
    base = f"haparchida-aec-orchestrator decide --project . {qid}"
    if value is None:
        return base + " --value '<your answer>'  (or --dismiss)"
    if value == DISMISS:
        return base + " --dismiss"
    return base + " --value " + shlex.quote(value)


def build_questions(
    tiles: list[dict[str, Any]], decisions: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """Turn collector flags into questions, attach the latest decision, open ones first."""
    latest = latest_decisions(decisions or [])
    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for tile in tiles:
        for flag in tile.get("flags") or []:
            values = list(flag.get("values") or [])
            qid = question_id(str(flag["kind"]), str(flag["source"]), str(flag["key"]), values)
            if qid in seen_ids:
                continue
            seen_ids.add(qid)
            decision = latest.get(qid)
            if decision is None:
                state = "open"
            elif decision.get("dismissed"):
                state = "dismissed"
            else:
                state = "decided"
            out.append(
                {
                    "schema": QUESTION_SCHEMA,
                    "id": qid,
                    "state": state,
                    "kind": flag["kind"],
                    "tool": flag.get("tool", tile.get("tool")),
                    "severity": flag.get("severity", "info"),
                    "title": flag.get("title", ""),
                    "text": flag.get("text", ""),
                    "subject": flag.get("subject", ""),
                    "source": flag["source"],
                    "key": flag["key"],
                    "values": values,
                    "options": answer_options(flag),
                    "waiting_since": flag.get("seen_at"),
                    "decision": _decision_summary(decision),
                    "decide_command": decide_command(qid),
                }
            )
    out.sort(
        key=lambda q: (
            q["state"] != "open",
            SEVERITY_RANK.get(q["severity"], 3),
            q["waiting_since"] or "9999",
            q["id"],
        )
    )
    return out


def latest_decisions(decisions: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for d in decisions:
        qid = d.get("question_id")
        if isinstance(qid, str):
            latest[qid] = d
    return latest


def _decision_summary(decision: dict[str, Any] | None) -> dict[str, Any] | None:
    if decision is None:
        return None
    out: dict[str, Any] = {
        "decision_id": decision.get("decision_id"),
        "value": decision.get("value"),
        "dismissed": bool(decision.get("dismissed")),
        "note": decision.get("note", ""),
        "at": decision.get("at"),
    }
    if decision.get("actor_role"):
        out["actor_role"] = decision["actor_role"]
    if decision.get("rationale_code"):
        out["rationale_code"] = decision["rationale_code"]
    if decision.get("evidence_refs"):
        out["evidence_refs"] = decision["evidence_refs"]
    return out


def decision_states(decisions: list[dict[str, Any]], questions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Decisions newest first, each marked `current`, `replaced` (a later decision) or `superseded` (source changed)."""
    present = {q["id"] for q in questions}
    latest = latest_decisions(decisions)
    out = []
    for d in reversed(decisions):
        qid = d.get("question_id")
        if latest.get(qid) is not d:
            status = "replaced"
        elif qid not in present:
            status = "superseded"
        else:
            status = "current"
        out.append({**d, "status": status})
    return out


def find_question(questions: list[dict[str, Any]], qid: str) -> dict[str, Any] | None:
    for q in questions:
        if q["id"] == qid:
            return q
    return None
