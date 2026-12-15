# SPDX-License-Identifier: Apache-2.0
"""`sync`: reconcile every card in a project into `_orchestrator/` (local AI only with `--llm`).

Steps: discover and validate cards (converter cards, else hub-adapter cards) →
link files to CDE containers (tiers T1–T6) → storeys → spaces → reconcile each
key → apply the user's decisions → write `registry.json`, append `events.jsonl`,
regenerate `_status.md`. Standard library only. Nothing outside
`_orchestrator/` is written.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Callable

from ..adjudicate.runner import load_proposals, run_adjudication
from ..adjudicate.tasks import PROMPT_HASH, build_tasks
from ..monitor.collect import Workspace
from ..monitor.decisions import load_decisions
from ..monitor.questions import answer_options, decide_command, latest_decisions, question_id
from .decision_graph import decision_graph_path, write_decision_graph
from .discover import discover
from .events import append_events, derive_events
from .lock import workspace_lock
from .reconcile import HUB
from .registry import build_registry, load_registry, registry_path, write_registry
from .status_md import write_status

__all__ = ["run_sync", "load_registry", "registry_path"]

_TASK_TO_CLAIM_KEY = {
    "map_level_label": "level_code",
    "infer_discipline": "discipline",
    "match_room_to_space": "x.adjudicate.ifc_space",
}
_PROTECTED_STATES = frozenset({"agreed", "single_source", "conflict", "decided", "historical"})


def _apply_proposals(
    registry: dict[str, Any],
    proposals: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
) -> None:
    """Attach verified/pending AI proposals onto missing entity slots without touching observed data.

    Every proposed value stays at confidence "low" with an info question until the user approves it,
    so `--context` never fills it (CARD_SPEC rule 3). A dismissed value is left out of `resolved`.
    """
    if not proposals:
        return
    latest = latest_decisions(decisions)
    entities_by_key = {e["key"]: e for e in registry.get("entities") or []}
    questions = registry.setdefault("open_questions", [])
    seen_qids = {q["id"] for q in questions if q.get("id")}

    for p in proposals:
        pstate = p.get("state")
        if pstate not in ("proposed_verified", "proposed_pending"):
            continue
        ckey = _TASK_TO_CLAIM_KEY.get(str(p.get("task") or ""))
        target = str(p.get("target") or "")
        val = p.get("proposed_value")
        if not ckey or target not in entities_by_key or val is None:
            continue
        ent = entities_by_key[target]
        resolved = ent.setdefault("resolved", {})
        cur = resolved.get(ckey)
        if isinstance(cur, dict) and (cur.get("state") in _PROTECTED_STATES or cur.get("value") is not None):
            continue

        # verified or pending -> surface a human-oversight `pending_proposal` question
        checks_note = (
            "passed all deterministic checks" if pstate == "proposed_verified" else "did not pass all deterministic checks"
        )
        values = [
            {
                "label": f"Local AI ({p.get('model') or 'local'})",
                "value": str(val),
                "source": str(p.get("proposal_id") or "proposal"),
            }
        ]
        flag = {
            "kind": "pending_proposal",
            "tool": HUB,
            "source": target,
            "key": ckey,
            "severity": "info",
            "title": f"Review local AI proposal for {target} ({ckey})",
            "text": (
                f"Local model {p.get('model') or 'local'} proposed {ckey} = {val!r} "
                f"({checks_note}). Approve the value or dismiss it with decide; it is not used until you approve it."
            ),
            "values": values,
            "options": [
                {"value": str(val), "label": f"Accept proposed value: {val}"},
            ],
            "values_are_choices": False,
            "subject": target,
            "seen_at": p.get("generated_at") or registry.get("generated_at"),
        }
        qid = question_id(flag["kind"], flag["source"], flag["key"], flag["values"])
        flag["id"] = qid
        d = latest.get(qid)
        if d and not d.get("dismissed") and d.get("value") is not None:
            resolved[ckey] = {
                "value": str(d["value"]),
                "state": "decided",
                "confidence": "exact",
                "question_id": qid,
                "decision_id": d.get("decision_id"),
            }
            qstate = "decided"
        elif d and d.get("dismissed"):
            qstate = "dismissed"  # rejected by the user: the proposed value does not enter `resolved`
        else:
            resolved[ckey] = {
                "value": val,
                "state": pstate,
                "confidence": "low",
                "proposal_id": p.get("proposal_id"),
                "question_id": qid,
            }
            qstate = "open"

        if qid not in seen_qids:
            seen_qids.add(qid)
            q = {
                **flag,
                "state": qstate,
                "flag_options": flag["options"],
                "options": answer_options(flag),
                "decide_command": decide_command(qid),
            }
            if d:
                q["decision"] = {
                    "decision_id": d.get("decision_id"),
                    "value": d.get("value"),
                    "dismissed": bool(d.get("dismissed")),
                    "at": d.get("at"),
                }
            questions.append(q)

    questions.sort(key=lambda q: (q["state"] != "open", q["kind"], q["source"], q["key"], q["id"]))
    registry["stats"]["keys"] = dict(
        sorted(Counter(v["state"] for ent in registry["entities"] for v in ent["resolved"].values()).items())
    )
    registry["stats"]["questions"] = dict(sorted(Counter(q["state"] for q in questions).items()))


def _ledger_proposals(ws: Workspace, registry: dict[str, Any]) -> list[dict[str, Any]]:
    """Proposals already in `proposals.jsonl` that still fit the current registry (no model call).

    Used by a sync without `--llm`, so AI proposals and the user's decisions on them survive.
    Only proposals for a current task input with the current prompt are kept; per input the
    latest ledger record wins. Results come in task order, as in a sync with `--llm`.
    """
    existing = load_proposals(ws)
    if not existing:
        return []
    latest: dict[str, dict[str, Any]] = {}
    for p in existing:
        if p.get("prompt_hash") != PROMPT_HASH:
            continue
        if (p.get("checks") or {}).get("llm_reachable") is False:
            continue
        latest[str(p.get("input_sha256") or "")] = p
    out: list[dict[str, Any]] = []
    for task in build_tasks(registry):
        p = latest.get(task["input_sha256"])
        if p is not None:
            out.append(p)
    return out


def run_sync(
    project: Any,
    *,
    generated_at: str | None = None,
    llm: str = "off",
    llm_call: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
    llm_model: str | None = None,
) -> dict[str, Any]:
    ws = project if isinstance(project, Workspace) else Workspace.open(project)
    with workspace_lock(ws):
        previous = load_registry(ws)
        entries = discover(ws)
        decisions = load_decisions(ws)
        registry = build_registry(ws, entries, decisions, generated_at=generated_at)
        registry["llm"] = llm
        adjudication: dict[str, Any] | None = None
        if llm != "off":
            adjudication = run_adjudication(
                ws,
                registry,
                backend=llm,
                generated_at=registry["generated_at"],
                llm_call=llm_call,
                model_name=llm_model,
            )
            _apply_proposals(registry, adjudication["proposals"], decisions)
            registry["stats"]["proposals"] = {
                "total": adjudication["proposals_total"],
                "verified": adjudication["verified"],
                "pending": adjudication["pending"],
                "rejected": adjudication["rejected"],
            }
        else:
            # Without --llm: re-apply the proposals already on file, so a decision on one is not lost.
            _apply_proposals(registry, _ledger_proposals(ws, registry), decisions)
        written = write_registry(ws, registry)
        graph_written = write_decision_graph(ws, registry, decisions)
        appended = append_events(ws, derive_events(registry, previous))
        status_written = write_status(
            ws, registry, proposals=adjudication["proposals"] if adjudication is not None else None
        )
    open_qs = [q for q in registry["open_questions"] if q["state"] == "open"]
    result: dict[str, Any] = {
        "registry": ws.rel(registry_path(ws)),
        "registry_written": written,
        "decision_graph": ws.rel(decision_graph_path(ws)),
        "decision_graph_written": graph_written,
        "status_written": status_written,
        "events_appended": appended,
        "generated_at": registry["generated_at"],
        "llm": registry.get("llm", llm),
        "stats": registry["stats"],
        "open_questions": [{"id": q["id"], "title": q["title"]} for q in open_qs],
    }
    if adjudication is not None:
        result["adjudication"] = {
            k: v for k, v in adjudication.items() if k != "proposals"
        }
    return result
