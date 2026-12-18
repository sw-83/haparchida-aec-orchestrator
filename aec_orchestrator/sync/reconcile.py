# SPDX-License-Identifier: Apache-2.0
"""Sync step 6 and 7: reconcile each key of an entity, then apply the user's decisions.

States: `agreed` (two or more sources agree), `single_source`, `conflict` (an open
question), `decided` (the user answered), `unresolved` (only low-confidence
claims, or descriptive keys such as names that differ between sources),
`historical` (an older revision's sheet shows the status at issue; no question).

RULES 4 and 5 of CARD_SPEC.md: a conflict needs two claims with confidence
medium or higher, from different (tool, source) pairs, that disagree.
Low-confidence claims never create a conflict. Context echoes are ignored.
Conflicts are never resolved automatically.
"""

from __future__ import annotations

from typing import Any

from ..contract import card_check
from ..monitor.questions import question_id
from .claims import CONFIDENCE_RANK

STRONG = {"exact", "high", "medium"}
# Descriptive keys: sources may word them differently, so a difference is not a conflict.
DESCRIPTIVE_KEYS = {
    "title", "space.name", "storey.name", "storey.long_name", "model.authored_at", "model.authoring_app",
    "phase", "review_outcome", "artifact.filename", "uploaded_at", "approved_at",
}
# Identity keys whose values are collected, not compared (several models, several files).
MULTI_KEYS = {"storey.global_id", "space.global_id", "artifact.sha256"}
CONFLICT_KIND = "registry_conflict"
HUB = "aec-orchestrator"
CDE_TOOL = "haparchida-cde-json"
# Keys a sheet prints when it is issued; on an older revision they show the state at issue.
ISSUE_KEYS = {"status", "suitability"}
HISTORICAL_NOTE = ("the sheet shows the status printed when it was issued; the CDE knows a newer revision, "
                   "so the register's value is used")


def _same(key: str, a: Any, b: Any) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        if key.endswith("area_m2"):
            return abs(a - b) <= max(0.5, 0.02 * max(abs(a), abs(b)))
        if key.endswith("elevation_m"):
            return abs(a - b) <= 0.05
        return a == b
    if isinstance(a, str) and isinstance(b, str):
        if key == "discipline":
            # A trade and its group agree (electrical, plumbing and mechanical are part of mep).
            parent = card_check.vocab()["discipline"].get("hierarchy", {})
            a, b = a.strip().casefold(), b.strip().casefold()
            return a == b or parent.get(a) == b or parent.get(b) == a
        return a.strip().casefold() == b.strip().casefold()
    return card_check.canonical_dumps(a) == card_check.canonical_dumps(b)


def _basis(rec: dict[str, Any]) -> str | None:
    return (rec.get("qualifiers") or {}).get("area_basis")


def _clusters(key: str, recs: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    clusters: list[list[dict[str, Any]]] = []
    for rec in sorted(recs, key=lambda r: (CONFIDENCE_RANK.get(r["confidence"], 9), r["claim_id"])):
        for cluster in clusters:
            head = cluster[0]
            if key.endswith("area_m2") and _basis(head) and _basis(rec) and _basis(head) != _basis(rec):
                continue
            if _same(key, head["value"], rec["value"]):
                cluster.append(rec)
                break
        else:
            clusters.append([rec])
    return clusters


def _pairs(recs: list[dict[str, Any]]) -> set[tuple[str, str]]:
    return {(r["tool"], r["source_sha256"]) for r in recs}


def _cross_source(clusters: list[list[dict[str, Any]]]) -> bool:
    """True when two claims in different value groups come from different (tool, source) pairs."""
    for i, a in enumerate(clusters):
        for b in clusters[i + 1:]:
            if any((ra["tool"], ra["source_sha256"]) != (rb["tool"], rb["source_sha256"]) for ra in a for rb in b):
                return True
    return False


def _short(tool: str) -> str:
    return tool.replace("haparchida-", "")


def conflict_values(clusters: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    values = []
    for cluster in clusters:
        head = cluster[0]
        tools = sorted({_short(r["tool"]) for r in cluster})
        sources = sorted({f"{_short(r['tool'])}:{r['source_filename']}" for r in cluster})
        values.append({"label": " + ".join(tools), "value": str(head["value"]), "source": "; ".join(sources[:4])})
    return sorted(values, key=lambda v: (v["label"], v["value"]))


def _typed(decided: str, clusters: list[list[dict[str, Any]]]) -> Any:
    for cluster in clusters:
        if str(cluster[0]["value"]) == decided:
            return cluster[0]["value"]
    return decided


def resolve_entity(
    entity_key: str,
    records: list[dict[str, Any]],
    latest: dict[str, dict[str, Any]],
    seen_at: dict[str, str],
    *,
    historical: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Resolve every key of one entity. Returns (resolved, question flags).

    `historical`: the entity is an older revision (the CDE knows a newer one). A sheet's status or
    suitability that differs from the CDE is then the state at issue, not a conflict (state
    `historical`, no question); `build_registry` warns when this repeats on one container.
    """
    resolved: dict[str, Any] = {}
    questions: list[dict[str, Any]] = []
    by_key: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        if rec["origin"] == "context":
            continue
        by_key.setdefault(rec["key"], []).append(rec)
    for key in sorted(by_key):
        recs = by_key[key]
        ids = sorted({r["claim_id"] for r in recs})
        if key in MULTI_KEYS:
            values = sorted({str(r["value"]) for r in recs})
            resolved[key] = {"value": values if len(values) > 1 else values[0], "state": "agreed" if len(_pairs(recs)) > 1 else "single_source",
                             "claims": ids}
            continue
        # "unknown" is the absence of a statement: it never contradicts a source that does state a value
        stated = [r for r in recs if r["value"] != "unknown"] or recs
        strong = [r for r in stated if r["confidence"] in STRONG]
        if not strong:
            resolved[key] = {"value": None, "state": "unresolved", "claims": ids, "note": "only low-confidence claims"}
            continue
        clusters = _clusters(key, strong)
        best = clusters[0][0]
        if len(clusters) == 1:
            state = "agreed" if len(_pairs(clusters[0])) > 1 else "single_source"
            resolved[key] = {"value": best["value"], "state": state, "claims": ids}
            continue
        if not _cross_source(clusters):
            resolved[key] = {"value": best["value"], "state": "single_source", "claims": ids,
                             "note": "one source states different values; the strongest claim is shown"}
            continue
        if key in DESCRIPTIVE_KEYS:
            resolved[key] = {"value": best["value"], "state": "unresolved", "claims": ids,
                             "note": "sources word it differently", "values": conflict_values(clusters)}
            continue
        values = conflict_values(clusters)
        if historical and key in ISSUE_KEYS:
            cde = [c for c in clusters if any(r["tool"] == CDE_TOOL for r in c)]
            if cde:
                resolved[key] = {"value": cde[0][0]["value"], "state": "historical", "claims": ids,
                                 "note": HISTORICAL_NOTE, "values": values}
                continue
        qid = question_id(CONFLICT_KIND, entity_key, key, values)
        involved = sorted({seen_at.get(r["card_id"], "") for r in strong if seen_at.get(r["card_id"])})
        questions.append({
            "id": qid,
            "kind": CONFLICT_KIND,
            "tool": HUB,
            "source": entity_key,
            "key": key,
            "severity": "warning",
            "title": f"{entity_key}: {key} differs between sources",
            "text": (f"The sources disagree on {key} for {entity_key}. Which value is right?"
                     + (" Decide from a proven source, such as the CDE's issue history or the delivery list."
                        if key in ISSUE_KEYS else "")),
            "values": values,
            "options": [],
            "subject": entity_key,
            "seen_at": involved[-1] if involved else None,
        })
        decision = latest.get(qid)
        if decision and not decision.get("dismissed") and decision.get("value") is not None:
            resolved[key] = {"value": _typed(str(decision["value"]), clusters), "state": "decided", "claims": ids,
                             "question_id": qid, "decision_id": decision.get("decision_id")}
        else:
            resolved[key] = {"value": None, "state": "conflict", "claims": ids, "question_id": qid,
                             "values": values, **({"dismissed": True} if decision and decision.get("dismissed") else {})}
    return resolved, questions
