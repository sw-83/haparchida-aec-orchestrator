# SPDX-License-Identifier: Apache-2.0
"""Sync step 5: spaces from IFC models and rooms from drawings get one key each.

The key is `space:<level_code>/<number>`. A number on a known storey is high
confidence. A drawing room without a level joins an IFC space only when its
number is unique among the IFC spaces (medium). Rooms from an older revision of
a drawing are left out: they describe that revision, not the current state.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from ..contract import card_check
from .claims import best_value, subject_records, subjects_of
from .levels import IFC_CONVERTER

VECTORPDF_CONVERTER = "haparchida-vectorpdf-json"


def _rel_map(entry: dict[str, Any], rel: str) -> dict[str, str]:
    return {r["from"]: r["to"] for r in entry["card"].get("relations") or [] if r.get("rel") == rel}


def spaces(
    entries: list[dict[str, Any]],
    gid_to_storey: dict[str, str],
    current_cards: set[str],
    card_level: dict[str, str] | None = None,
    decided_cross_storey: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Space groups by key. `card_level` gives a drawing's level from its linked container (CDE register)."""
    card_level = card_level or {}
    decided_cross_storey = decided_cross_storey or {}
    groups: dict[str, dict[str, Any]] = {}
    ifc_numbers: dict[str, list[str]] = defaultdict(list)
    skipped: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []

    def add(key: str, recs: list[dict[str, Any]], member: str, how: str, confidence: str) -> None:
        g = groups.setdefault(key, {"key": key, "records": [], "members": [], "matches": []})
        g["records"].extend(recs)
        g["members"].append(member)
        g["matches"].append({"member": member, "rule": how, "confidence": confidence})

    for entry in entries:
        if entry["converter"] != IFC_CONVERTER:
            continue
        in_storey = _rel_map(entry, "in_storey")
        for subject in subjects_of(entry, "space"):
            recs = subject_records(entry, subject)
            gid = best_value(recs, "space.global_id") or subject["ref"].split(":", 1)[-1]
            storey_ref = in_storey.get(subject["ref"], "")
            storey_key = gid_to_storey.get(storey_ref.split(":", 1)[-1], "")
            level = storey_key.split(":", 1)[1] if storey_key.startswith("storey:") and not storey_key.startswith("storey:gid:") else None
            bldg = best_value(recs, "building.id")
            if bldg and level and "/" not in level:
                level = f"{bldg}/{level}"
            number = best_value(recs, "space.number")
            name = best_value(recs, "space.name")
            role = best_value(recs, "space.role")
            is_mep = role == "mep_space"
            suffix = "@mep" if is_mep else ""
            if number and level:
                key, how, conf = f"space:{level}/{number}{suffix}", "number on storey", "high"
            elif number:
                key, how, conf = f"space:?/{number}{suffix}", "number, storey unknown", "medium"
            elif name and level:
                key, how, conf = f"space:{level}/name:{card_check.normalize_text(name)}{suffix}", "name on storey", "medium"
            else:
                key, how, conf = f"space:gid:{gid}", "no number", "low"
            if number and not is_mep:
                ifc_numbers[str(number)].append(key)
            add(key, recs, f"ifc:{gid}", how, conf)

    def on_level(level: str, number: str) -> str:
        """The space key for a room on a level. A drawing often names no building; when exactly one building of the
        models has this room on this level, the room belongs there."""
        key = f"space:{level}/{number}"
        if key in ifc_numbers.get(number, []):
            return key
        hits = {k for k in ifc_numbers.get(number, []) if k.startswith("space:") and k.endswith(f"/{level}/{number}")}
        return next(iter(hits)) if len(hits) == 1 else key

    for entry in entries:
        if entry["converter"] != VECTORPDF_CONVERTER:
            continue
        for subject in subjects_of(entry, "space"):
            recs = subject_records(entry, subject)
            number = best_value(recs, "space.number")
            if not number:
                continue
            member = f"drawing:{entry['card']['source']['filename']}#{number}"
            if entry["card_id"] not in current_cards:
                skipped.append({"member": member, "reason": "drawing is not the current revision"})
                continue
            level = best_value(recs, "level_code")
            if level:
                add(on_level(str(level), str(number)), recs, member, "number on drawing level", "high")
            elif card_level.get(entry["card_id"]):
                add(on_level(card_level[entry["card_id"]], str(number)), recs, member, "number on the container's level", "medium")
            elif len(set(ifc_numbers.get(str(number), []))) == 1:
                add(ifc_numbers[str(number)][0], recs, member, "number unique in the models", "medium")
            else:
                add(f"space:?/{number}", recs, member, "number, level unknown", "low")

    # Cross-storey room check: drawing room with no IFC match on its level,
    # when a unique architectural IFC space shares the exact same room number on another storey.
    for key in list(sorted(groups)):
        g = groups[key]
        has_drawing = any(m.startswith("drawing:") for m in g["members"])
        has_ifc = any(m.startswith("ifc:") for m in g["members"])
        if not (has_drawing and not has_ifc):
            continue
        number = best_value(g["records"], "space.number")
        if not number:
            continue
        cands = sorted(set(ifc_numbers.get(str(number), [])) - {key})
        if len(cands) != 1:
            continue
        ifc_key = cands[0]
        ifc_group = groups.get(ifc_key)
        if not ifc_group:
            continue
        draw_area = best_value(g["records"], "space.area_m2")
        ifc_area = best_value(ifc_group["records"], "space.area_m2")
        draw_src = next((r["source_filename"] for r in g["records"] if r["tool"] == VECTORPDF_CONVERTER), key)
        ifc_src = next((r["source_filename"] for r in ifc_group["records"] if r["tool"] == IFC_CONVERTER), ifc_key)
        issues.append({
            "kind": "cross_storey_room_match",
            "entity": key,
            "drawing_key": key,
            "ifc_key": ifc_key,
            "number": str(number),
            "drawing_area": draw_area,
            "ifc_area": ifc_area,
            "drawing_source": draw_src,
            "ifc_source": ifc_src,
            "tool": VECTORPDF_CONVERTER,
            "filename": draw_src,
            "subject_ref": key,
        })
        if decided_cross_storey.get(key) == "same_room":
            ifc_group["records"].extend(g["records"])
            ifc_group["members"].extend(g["members"])
            ifc_group["matches"].extend(g["matches"])
            del groups[key]

    for g in groups.values():
        g["members"] = sorted(set(g["members"]))
    return {"groups": groups, "skipped": skipped, "issues": issues}
