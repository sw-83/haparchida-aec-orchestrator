# SPDX-License-Identifier: Apache-2.0
"""Layer 2 — Stable AEC Query & Action Contract (transport-agnostic).

Decouples the MCP JSON-RPC transport (`mcp_server.py`, Layer 1) from the local
workspace file/subprocess backend (Layer 3), and implements iterative agentic
query methods (`query_issues`, `query_validations`, `get_decision_graph`, `search_claims`).
Standard library only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .monitor import Workspace
from .sync.decision_graph import build_decision_graph, load_decision_graph
from .sync.registry import load_registry


class AecQueryContract:
    """Stable read-only query interface over a synced haparchida project workspace."""

    def __init__(self, project: Path | str) -> None:
        self.root = Path(project).resolve()

    def workspace(self) -> Workspace:
        return Workspace.open(self.root)

    def require_registry(self) -> dict[str, Any]:
        reg = load_registry(self.workspace())
        if reg is None:
            raise ValueError("No registry yet: the user runs 'haparchida-aec-orchestrator sync <project>' first.")
        return reg

    def query_issues(
        self,
        *,
        status: str | None = None,
        container: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """List first-class BCF `issue` entities from the registry with optional status/container filters."""
        reg = self.require_registry()
        st_f = (status or "").strip().casefold()
        c_f = (container or "").strip().casefold()
        out: list[dict[str, Any]] = []
        for ent in reg.get("entities") or []:
            if ent.get("type") != "issue":
                continue
            res = ent.get("resolved") or {}
            istatus = str((res.get("issue.status") or {}).get("value") or "")
            if st_f and istatus.casefold() != st_f:
                continue
            affected = [str(lk.get("to") or "") for lk in (ent.get("links") or []) if lk.get("rel") == "affects"]
            if c_f and not any(c_f in a.casefold() for a in affected):
                continue
            out.append({
                "key": ent["key"],
                "guid": (res.get("issue.guid") or {}).get("value"),
                "status": istatus or None,
                "priority": (res.get("issue.priority") or {}).get("value"),
                "assigned_role": (res.get("issue.assigned_role") or {}).get("value"),
                "affects": sorted(set(affected)),
            })
        out = out[: max(1, min(int(limit), 500))]
        return {"count": len(out), "issues": out}

    def query_validations(
        self,
        *,
        standard: str | None = None,
        status: str | None = None,
        container: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """List IDS / LOIN / SHACL `validation_check` entities with optional filters."""
        reg = self.require_registry()
        std_f = (standard or "").strip().casefold()
        st_f = (status or "").strip().casefold()
        c_f = (container or "").strip().casefold()
        out: list[dict[str, Any]] = []
        for ent in reg.get("entities") or []:
            if ent.get("type") != "validation_check":
                continue
            res = ent.get("resolved") or {}
            vstd = str((res.get("validation.standard") or {}).get("value") or "")
            vst = str((res.get("validation.status") or {}).get("value") or "")
            if std_f and vstd.casefold() != std_f:
                continue
            if st_f and vst.casefold() != st_f:
                continue
            targets = [str(lk.get("to") or "") for lk in (ent.get("links") or []) if lk.get("rel") == "validates"]
            if c_f and not any(c_f in t.casefold() for t in targets):
                continue
            out.append({
                "key": ent["key"],
                "standard": vstd or None,
                "status": vst or None,
                "rule_id": (res.get("validation.rule_id") or {}).get("value"),
                "validates": sorted(set(targets)),
            })
        out = out[: max(1, min(int(limit), 500))]
        return {"count": len(out), "validations": out}

    def get_decision_graph(
        self,
        *,
        question_id: str | None = None,
        entity: str | None = None,
    ) -> dict[str, Any]:
        """Return `_orchestrator/decision_graph.json` (filtered optionally by `question_id` or `entity`)."""
        ws = self.workspace()
        graph = load_decision_graph(ws)
        if graph is None:
            reg = self.require_registry()
            from .monitor.decisions import load_decisions
            from .adjudicate.runner import load_proposals

            graph = build_decision_graph(reg, load_decisions(ws), load_proposals(ws))

        if not question_id and not entity:
            return graph

        keep_nodes: set[str] = set()
        for n in graph.get("nodes") or []:
            if question_id and n.get("question_id") == question_id:
                keep_nodes.add(n["id"])
            if entity and (n.get("entity_key") == entity or n.get("subject") == entity or n.get("target") == entity):
                keep_nodes.add(n["id"])
        # Expand 1 hop across edges
        for e in graph.get("edges") or []:
            if e["from"] in keep_nodes or e["to"] in keep_nodes:
                keep_nodes.add(e["from"])
                keep_nodes.add(e["to"])

        nodes = [n for n in (graph.get("nodes") or []) if n["id"] in keep_nodes]
        edges = [e for e in (graph.get("edges") or []) if e["from"] in keep_nodes and e["to"] in keep_nodes]
        return {
            "schema": graph["schema"],
            "workspace": graph.get("workspace"),
            "generated_at": graph.get("generated_at"),
            "filter": {"question_id": question_id, "entity": entity},
            "summary": {"node_count": len(nodes), "edge_count": len(edges)},
            "nodes": nodes,
            "edges": edges,
        }

    def search_claims(
        self,
        *,
        key: str | None = None,
        value_contains: str | None = None,
        tool: str | None = None,
        entity_type: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Iterative cross-entity claim search (key, value substring, producer tool, entity type)."""
        reg = self.require_registry()
        needle = (value_contains or "").strip().casefold()
        tool_f = (tool or "").strip().casefold()
        out: list[dict[str, Any]] = []
        cap = max(1, min(int(limit), 500))
        for ent in reg.get("entities") or []:
            if entity_type and ent.get("type") != entity_type:
                continue
            for cl in ent.get("claims") or []:
                if key and cl.get("key") != key:
                    continue
                if tool_f and tool_f not in str(cl.get("tool") or "").casefold():
                    continue
                if needle and needle not in str(cl.get("value") or "").casefold():
                    continue
                out.append({
                    "entity": ent["key"],
                    "entity_type": ent["type"],
                    "key": cl.get("key"),
                    "value": cl.get("value"),
                    "raw": cl.get("raw"),
                    "tool": cl.get("tool"),
                    "filename": cl.get("source_filename") or cl.get("filename"),
                    "evidence": cl.get("evidence"),
                    "confidence": cl.get("confidence"),
                    "origin": cl.get("origin"),
                })
                if len(out) >= cap:
                    return {"count": len(out), "claims": out}
        return {"count": len(out), "claims": out}
