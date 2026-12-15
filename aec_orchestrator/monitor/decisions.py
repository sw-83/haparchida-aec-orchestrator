# SPDX-License-Identifier: Apache-2.0
"""The user's decision log: `_orchestrator/decisions.jsonl`, append-only.

One line per decision (`haparchida.decision/1`). A later decision on the same
question supersedes the earlier one; nothing is ever rewritten or deleted.
Recording the same answer twice is a no-op.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..agent_kit.hooks._common import detect_privacy_leaks
from ..lock import workspace_lock
from .collect import Workspace, read_jsonl
from .questions import CUSTOM, DISMISS, latest_decisions

DECISION_SCHEMA = "haparchida.decision/1"
DECISIONS_FILE = "decisions.jsonl"
NOTE_MAX_CHARS = 2000
VALUE_MAX_CHARS = 500


def decisions_path(ws: Workspace) -> Path:
    return ws.orchestrator_dir / DECISIONS_FILE


def load_decisions(ws: Workspace) -> list[dict[str, Any]]:
    path = decisions_path(ws)
    if not path.is_file():
        return []
    return [d for d in read_jsonl(path) if d.get("schema") == DECISION_SCHEMA]


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def record_decision(
    ws: Workspace,
    question: dict[str, Any],
    *,
    value: str | None = None,
    dismiss: bool = False,
    note: str = "",
    actor: str = "user",
    via: str = "cli",
    at: str | None = None,
    actor_role: str | None = None,
    rationale_code: str | None = None,
    evidence_refs: list[str] | None = None,
) -> tuple[dict[str, Any], bool]:
    """Append a decision for `question`. Returns (entry, appended); appended is False for a repeat.

    A repeat is the same answer with the same note or with no note; a new note on the same answer is appended.
    Optional `actor_role`, `rationale_code`, and `evidence_refs` record who decided (by role), why, and on which evidence.
    """
    if dismiss == (value is not None):
        raise ValueError("give exactly one of a value or dismiss")
    if value is not None:
        value = value.strip()
        if not value or value in {CUSTOM, DISMISS}:
            raise ValueError("give the answer itself as the value (or use dismiss)")
        if len(value) > VALUE_MAX_CHARS:
            raise ValueError(f"value is longer than {VALUE_MAX_CHARS} characters")
    note = (note or "").strip()
    if len(note) > NOTE_MAX_CHARS:
        raise ValueError(f"note is longer than {NOTE_MAX_CHARS} characters")
    clean_role = (actor_role or "").strip() or None
    clean_rationale = (rationale_code or "").strip() or None
    clean_refs = [str(r).strip() for r in (evidence_refs or []) if str(r).strip()]
    privacy_blob = "\n".join(
        [value or "", note, clean_role or "", clean_rationale or ""] + clean_refs
    )
    leaks = detect_privacy_leaks(privacy_blob)
    if leaks:
        raise ValueError("refused: the answer or note " + " and ".join(leaks))

    with workspace_lock(ws):
        existing = load_decisions(ws)
        previous = latest_decisions(existing).get(question["id"])
        if (
            previous is not None
            and bool(previous.get("dismissed")) == dismiss
            and previous.get("value") == value
            and (not note or previous.get("note", "") == note)
            and (clean_role is None or previous.get("actor_role") == clean_role)
            and (clean_rationale is None or previous.get("rationale_code") == clean_rationale)
        ):
            return previous, False

        at = at or _now()
        supersedes = previous.get("decision_id") if previous else None
        # The ID covers the note and the decision it replaces, so it stays unique within one second.
        digest = hashlib.sha256(
            json.dumps([question["id"], value, dismiss, note, at, supersedes, len(existing)]).encode()
        ).hexdigest()
        snapshot_values = question.get("values")
        if detect_privacy_leaks(json.dumps(snapshot_values, ensure_ascii=False)):
            snapshot_values = "(withheld: the values hold an e-mail address or a home path)"
        entry: dict[str, Any] = {
            "schema": DECISION_SCHEMA,
            "decision_id": "D-" + digest[:12],
            "question_id": question["id"],
            "question": {
                "kind": question.get("kind"),
                "tool": question.get("tool"),
                "title": question.get("title"),
                "source": question.get("source"),
                "values": snapshot_values,
            },
            "value": value,
            "dismissed": dismiss,
            "note": note,
            "actor": actor,
            "via": via,
            "at": at,
            "supersedes": supersedes,
        }
        if clean_role is not None:
            entry["actor_role"] = clean_role
        if clean_rationale is not None:
            entry["rationale_code"] = clean_rationale
        if clean_refs:
            entry["evidence_refs"] = clean_refs
        path = decisions_path(ws)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
        return entry, True
