# SPDX-License-Identifier: Apache-2.0
"""Claim records: a card claim plus its provenance (RULES 1: tool, version, source hash, card, evidence)."""

from __future__ import annotations

from typing import Any

from ..contract import card_check

CONFIDENCE_RANK = {"exact": 0, "high": 1, "medium": 2, "low": 3}


def record(entry: dict[str, Any], subject: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
    card = entry["card"]
    rec = {
        "key": c["key"],
        "value": c["value"],
        "raw": c.get("raw"),
        "unit": c.get("unit"),
        "qualifiers": c.get("qualifiers") or {},
        "origin": c["origin"],
        "confidence": c["confidence"],
        "method": c["method"],
        "evidence": c["evidence"],
        "tool": entry["converter"],
        "producer": entry["producer"],
        "producer_kind": entry["producer_kind"],
        "card_id": card["card_id"],
        "source_sha256": card["source"]["sha256"],
        "source_filename": card["source"]["filename"],
        "subject_ref": subject["ref"],
    }
    rec["claim_id"] = "clm_" + card_check.stable_hash(
        rec["card_id"], rec["subject_ref"], rec["key"], rec["evidence"], card_check.canonical_dumps(rec["value"])
    )
    return rec


def subject_records(entry: dict[str, Any], subject: dict[str, Any]) -> list[dict[str, Any]]:
    return [record(entry, subject, c) for c in subject.get("claims") or []]


def best(records: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    """The strongest claim for `key` (exact > high > medium > low; observed before derived)."""
    cands = [r for r in records if r["key"] == key and r["origin"] != "context"]
    if not cands:
        return None
    return sorted(cands, key=lambda r: (CONFIDENCE_RANK.get(r["confidence"], 9), r["origin"] != "observed", r["claim_id"]))[0]


def best_value(records: list[dict[str, Any]], key: str) -> Any:
    r = best(records, key)
    return r["value"] if r else None


def subjects_of(entry: dict[str, Any], type_: str) -> list[dict[str, Any]]:
    return [s for s in entry["card"].get("subjects") or [] if s.get("type") == type_]
