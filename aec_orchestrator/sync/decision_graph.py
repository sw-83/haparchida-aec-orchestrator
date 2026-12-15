# SPDX-License-Identifier: Apache-2.0
"""Decision Provenance Graph (`_orchestrator/decision_graph.json`, `haparchida.decision_graph/1`).

Links every Question/Conflict -> Evidence Claims -> Local AI Proposals -> Human Decisions
(with contractual role, rationale code, and supersession chain) -> Affected Entities.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..adjudicate.runner import load_proposals
from ..monitor.questions import decision_states

DECISION_GRAPH_FILE = "decision_graph.json"
DECISION_GRAPH_SCHEMA = "haparchida.decision_graph/1"


def decision_graph_path(ws: Any) -> Path:
    return ws.orchestrator_dir / DECISION_GRAPH_FILE


def load_decision_graph(ws: Any) -> dict[str, Any] | None:
    path = decision_graph_path(ws)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("schema") == DECISION_GRAPH_SCHEMA else None


def build_decision_graph(
    registry: dict[str, Any],
    decisions: list[dict[str, Any]],
    proposals: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Construct the auditable Decision Provenance Graph from registry, decisions, and proposals."""
    questions = registry.get("open_questions") or []
    props = proposals or []
    d_states = decision_states(decisions, questions)

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    seen_nodes: set[str] = set()

    def add_node(nid: str, ntype: str, attrs: dict[str, Any]) -> None:
        if nid in seen_nodes:
            return
        seen_nodes.add(nid)
        nodes.append({"id": nid, "type": ntype, **attrs})

    entities_by_key = {e["key"]: e for e in (registry.get("entities") or [])}

    for q in questions:
        qid = str(q["id"])
        qnode = f"question:{qid}"
        add_node(qnode, "question", {
            "question_id": qid,
            "kind": q.get("kind"),
            "state": q.get("state"),
            "key": q.get("key"),
            "title": q.get("title"),
            "subject": q.get("subject"),
        })
        subj = str(q.get("subject") or "")
        if subj and subj in entities_by_key:
            enode = f"entity:{subj}"
            add_node(enode, "entity", {"entity_key": subj, "entity_type": entities_by_key[subj].get("type")})
            edges.append({"from": qnode, "rel": "affects_entity", "to": enode})
            # Link evidence claims for this key
            for cl in (entities_by_key[subj].get("claims") or []):
                if cl.get("key") == q.get("key"):
                    cnode = f"claim:{cl['claim_id']}"
                    add_node(cnode, "claim", {
                        "claim_id": cl["claim_id"],
                        "key": cl.get("key"),
                        "value": cl.get("value"),
                        "tool": cl.get("tool"),
                        "filename": cl.get("source_filename") or cl.get("filename"),
                        "evidence": cl.get("evidence"),
                    })
                    edges.append({"from": cnode, "rel": "evidences", "to": qnode})

    # Link AI proposals
    for p in props:
        pid = str(p.get("proposal_id") or "")
        if not pid:
            continue
        pnode = f"proposal:{pid}"
        add_node(pnode, "ai_proposal", {
            "proposal_id": pid,
            "task": p.get("task"),
            "target": p.get("target"),
            "model": p.get("model"),
            "proposed_value": p.get("proposed_value"),
            "state": p.get("state"),
            "all_checks_passed": bool(p.get("all_checks_passed")),
            "human_oversight_required": bool(p.get("human_oversight_required", True)),
            "data_sovereignty_tier": p.get("data_sovereignty_tier", "local_loopback"),
        })
        target = str(p.get("target") or "")
        if f"question:{target}" in seen_nodes:
            edges.append({"from": pnode, "rel": "proposes_for", "to": f"question:{target}"})
        elif target in entities_by_key:
            enode = f"entity:{target}"
            add_node(enode, "entity", {"entity_key": target, "entity_type": entities_by_key[target].get("type")})
            edges.append({"from": pnode, "rel": "proposes_for", "to": enode})

    # Link Human Decisions (with supersession chain)
    last_by_q: dict[str, str] = {}
    for d in reversed(d_states):  # chronological oldest -> newest
        did = str(d.get("decision_id") or "")
        qid = str(d.get("question_id") or "")
        if not did:
            continue
        dnode = f"decision:{did}"
        add_node(dnode, "human_decision", {
            "decision_id": did,
            "question_id": qid,
            "value": d.get("value"),
            "dismissed": bool(d.get("dismissed")),
            "status": d.get("status"),
            "via": d.get("via"),
            "actor_role": d.get("actor_role") or "unknown",
            "rationale_code": d.get("rationale_code") or "manual_review",
            "at": d.get("at"),
        })
        if f"question:{qid}" in seen_nodes:
            edges.append({"from": dnode, "rel": "decides", "to": f"question:{qid}"})
        if qid in last_by_q:
            edges.append({"from": dnode, "rel": "supersedes", "to": last_by_q[qid]})
        last_by_q[qid] = dnode

    nodes.sort(key=lambda n: (n["type"], n["id"]))
    edges.sort(key=lambda e: (e["from"], e["rel"], e["to"]))
    return {
        "schema": DECISION_GRAPH_SCHEMA,
        "workspace": registry.get("workspace"),
        "generated_at": registry.get("generated_at"),
        "summary": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "questions": sum(1 for n in nodes if n["type"] == "question"),
            "ai_proposals": sum(1 for n in nodes if n["type"] == "ai_proposal"),
            "human_decisions": sum(1 for n in nodes if n["type"] == "human_decision"),
        },
        "nodes": nodes,
        "edges": edges,
    }


def write_decision_graph(ws: Any, registry: dict[str, Any], decisions: list[dict[str, Any]]) -> bool:
    """Write `_orchestrator/decision_graph.json` when changed. Returns True when written."""
    graph = build_decision_graph(registry, decisions, load_proposals(ws))
    text = json.dumps(graph, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    path = decision_graph_path(ws)
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return True
