# SPDX-License-Identifier: Apache-2.0
"""One monitor snapshot (`haparchida.monitor/1`) for the dashboard, the CLI and the MCP server.

`build_snapshot` only reads. `record_history` appends one point to
`_orchestrator/monitor_history.jsonl`, and only when the counts changed; the
`monitor` command calls it, MCP reads do not.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .. import __version__
from ..agent_tools import validate_settings_dict
from ..contract import card_check
from ..kit_tools import CANONICAL_KIT
from .collect import Workspace, append_jsonl, collect_series, read_jsonl
from .decisions import load_decisions
from .mail_context import CONTEXT_FILE, attach
from .questions import build_questions, decision_states
from .runs import load_runs

MONITOR_SCHEMA = "haparchida.monitor/1"
HISTORY_FILE = "monitor_history.jsonl"
HISTORY_MAX_POINTS = 500


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# cde-json's status comparisons: the registry compares the same values itself once it exists.
# Its other discrepancies (for example one revision with two contents) stay questions.
REGISTRY_REPLACES = {"status_mismatch_register_vs_plankopf"}


def _registry_judges(flag: dict[str, Any]) -> bool:
    if flag.get("kind") != "cde_discrepancy":
        return False
    type_ = flag.get("discrepancy_type")
    return type_ in REGISTRY_REPLACES if type_ else "status" in str(flag.get("title") or "").split(": ", 1)[-1]


def registry_linked_notes(registry: dict[str, Any]) -> set[str]:
    """File names of the e-mail notes that the registry links to a container or revision."""
    names: set[str] = set()
    for entity in registry.get("entities") or []:
        if not isinstance(entity, dict) or not str(entity.get("key") or "").startswith(("container:", "revision:")):
            continue
        for claim in entity.get("claims") or []:
            if isinstance(claim, dict) and claim.get("tool") == "haparchida-outlook-markdown" and claim.get("source_filename"):
                names.add(str(claim["source_filename"]))
    return names


def registry_flags(registry: dict[str, Any]) -> list[dict[str, Any]]:
    """The registry's questions as collector flags, so they get the same IDs, states and decide flow."""
    keep = ("kind", "tool", "source", "key", "severity", "title", "text", "values", "subject", "seen_at", "values_are_choices")
    flags = []
    for q in registry.get("open_questions") or []:
        if isinstance(q, dict) and q.get("kind") and q.get("source") is not None:
            flag = {k: q[k] for k in keep if k in q}
            flag["options"] = q.get("flag_options") or []
            flags.append(flag)
    return flags


def build_snapshot(ws: Workspace, *, now: str | None = None) -> dict[str, Any]:
    from ..adjudicate.runner import load_proposals
    from ..sync.decision_graph import load_decision_graph
    from ..sync.registry import load_registry  # lazy: sync imports the monitor's readers

    tiles = collect_series(ws)
    decisions = load_decisions(ws)
    proposals = load_proposals(ws)
    dgraph = load_decision_graph(ws)
    registry = load_registry(ws)
    question_tiles = list(tiles)
    if registry is not None:
        linked_notes = registry_linked_notes(registry)
        for tile in tiles:
            flags_before = tile.get("flags") or []
            tile["flags"] = [
                f for f in flags_before
                if not _registry_judges(f)
                # a note that sync linked is no longer a question, even when cde-json did not link it
                and not (f.get("kind") == "mail_unlinked" and str(f.get("source") or "").rsplit("/", 1)[-1] in linked_notes)
            ]
            if tile["tool"] == "outlook-markdown" and (tile.get("counts") or {}).get("notes"):
                # notes linked by cde-json plus those linked by sync; without cde-json output there are no flags
                counts = tile["counts"]
                by_sync = sum(1 for f in flags_before if f.get("kind") == "mail_unlinked") - sum(
                    1 for f in tile["flags"] if f.get("kind") == "mail_unlinked")
                in_registry = sum(1 for f in tile.get("files") or [] if str(f).rsplit("/", 1)[-1] in linked_notes)
                counts["linked"] = min(counts["notes"], max(counts["linked"] + by_sync, in_registry))
                counts["unlinked"] = counts["notes"] - counts["linked"]
        question_tiles.append({"tool": "aec-orchestrator", "flags": registry_flags(registry)})
    questions = build_questions(question_tiles, decisions)
    for tile in tiles:
        tile.pop("flags", None)
        tile["open_questions"] = sum(1 for q in questions if q["tool"] == tile["tool"] and q["state"] == "open")
        if tile["present"] and tile["state"] == "needs_you" and tile["open_questions"] == 0:
            tile["state"] = "warning" if tile.get("warnings") else "ok"

    state_counts = Counter(q["state"] for q in questions)
    open_qs = [q for q in questions if q["state"] == "open"]
    runs = load_runs(ws)
    settings_problems = validate_settings_dict(ws.settings) if ws.settings_source != "defaults" else []
    if ws.settings_error:
        settings_problems = [ws.settings_error, *settings_problems]
    hub = {
        "tool": "aec-orchestrator",
        "version": __version__,
        "kit_hash": card_check.kit_hash(CANONICAL_KIT),
        "kit_ok": not card_check.verify_kit(CANONICAL_KIT),
        "settings": ws.settings_source,
        "settings_ok": not settings_problems,
        "settings_problems": settings_problems,
        "registry": registry is not None,
        "registry_info": None if registry is None else {
            "generated_at": registry.get("generated_at"),
            "stats": registry.get("stats") or {},
        },
        "runs": runs[:20],
        "runs_running": sum(1 for r in runs if r.get("status") == "running"),
        "runs_aborted": sum(1 for r in runs if r.get("status") == "aborted"),
        "open_questions": len(open_qs),
        "oldest_waiting": min((q["waiting_since"] for q in open_qs if q["waiting_since"]), default=None),
    }
    history = load_history(ws)
    generated_at = now or _now()
    states = decision_states(decisions, questions)
    mail_info = attach(ws.path(ws.output_rel("outlook_markdown", "raw/mail")) / CONTEXT_FILE, registry, questions, states, generated_at)
    return {
        "schema": MONITOR_SCHEMA,
        "generated_at": generated_at,
        "workspace": ws.name,
        "hub": hub,
        "series": tiles,
        "questions": questions,
        "question_counts": {s: state_counts.get(s, 0) for s in ("open", "decided", "dismissed")},
        "decisions": states[:200],
        "mail_context": mail_info,
        "ai_oversight": {
            "proposals_total": len(proposals),
            "proposals_verified": sum(1 for p in proposals if p.get("state") == "proposed_verified"),
            "proposals_pending": sum(1 for p in proposals if p.get("state") == "proposed_pending"),
            "proposals_rejected": sum(1 for p in proposals if p.get("state") == "rejected"),
            "human_decisions": len(decisions),
            "decision_graph": (dgraph or {}).get("summary") or {"node_count": 0, "edge_count": 0},
            "recent_proposals": proposals[-20:],
        },
        "semantic_verification": {
            "issues": sum(1 for e in ((registry or {}).get("entities") or []) if e.get("type") == "issue"),
            "validations_total": sum(1 for e in ((registry or {}).get("entities") or []) if e.get("type") == "validation_check"),
            "validations_failed": sum(
                1 for e in ((registry or {}).get("entities") or [])
                if e.get("type") == "validation_check" and (e.get("resolved") or {}).get("validation.status", {}).get("value") == "fail"
            ),
        },
        "history": history,
    }


def history_point(snapshot: dict[str, Any]) -> dict[str, Any]:
    counts = snapshot["question_counts"]
    return {
        "open": counts["open"],
        "decided": counts["decided"],
        "dismissed": counts["dismissed"],
        "decisions": snapshot["ai_oversight"]["human_decisions"],
        "series": {t["tool"]: dict(t.get("counts") or {}) for t in snapshot["series"] if t["present"]},
    }


def history_path(ws: Workspace) -> Path:
    return ws.orchestrator_dir / HISTORY_FILE


def load_history(ws: Workspace) -> list[dict[str, Any]]:
    path = history_path(ws)
    if not path.is_file():
        return []
    rows = [r for r in read_jsonl(path) if isinstance(r.get("at"), str)]
    return rows[-HISTORY_MAX_POINTS:]


def record_history(ws: Workspace, snapshot: dict[str, Any]) -> bool:
    """Append a history point when anything changed since the last one. Returns True when appended."""
    point = history_point(snapshot)
    history = load_history(ws)
    if history:
        last = {k: v for k, v in history[-1].items() if k != "at"}
        if last == point:
            return False
    row = {"at": snapshot["generated_at"], **point}
    append_jsonl(history_path(ws), [row])
    snapshot["history"] = (history + [row])[-HISTORY_MAX_POINTS:]
    return True
