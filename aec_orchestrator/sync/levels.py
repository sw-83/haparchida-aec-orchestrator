# SPDX-License-Identifier: Apache-2.0
"""Sync step 4: storeys get a level code from two independent rules.

* Name rule: the storey's name or long name through the kit's level vocabulary
  (only unambiguous, high-confidence labels count).
* Elevation rule: the storeys of one model sorted by elevation; `00` is the lowest
  storey at or above -0.5 m, the ones above are `01`, `02`, …, the ones below `B1`, `B2`, ….

Both agree: high confidence. Only one applies: medium. They disagree: a
`storey_level` question, and the storey keeps its own key until it is decided.
The canonical key is `storey:<level_code>`; the GlobalIds of every model are its members.
"""

from __future__ import annotations

from typing import Any

from ..contract import card_check
from .claims import best_value, subject_records, subjects_of

IFC_CONVERTER = "haparchida-ifc-json"
GROUND_TOLERANCE_M = -0.5


def _elevation_codes(storeys: list[dict[str, Any]]) -> dict[str, str]:
    with_elev = sorted((s for s in storeys if isinstance(s["elevation_m"], (int, float))), key=lambda s: (s["elevation_m"], s["gid"]))
    ground = next((i for i, s in enumerate(with_elev) if s["elevation_m"] >= GROUND_TOLERANCE_M), None)
    if ground is None:
        return {}
    codes = {}
    for i, s in enumerate(with_elev):
        offset = i - ground
        codes[s["gid"]] = f"{offset:02d}" if offset >= 0 else f"B{-offset}"
    return codes


def storeys(entries: list[dict[str, Any]], decided: dict[str, str], *, convention: str = "european") -> dict[str, Any]:
    """Storey groups by level code. `decided` maps a storey_level question's subject (`storey:gid:<gid>`) to a code."""
    groups: dict[str, dict[str, Any]] = {}
    gid_to_key: dict[str, str] = {}
    issues: list[dict[str, Any]] = []
    for entry in entries:
        if entry["converter"] != IFC_CONVERTER:
            continue
        model: list[dict[str, Any]] = []
        for subject in subjects_of(entry, "storey"):
            recs = subject_records(entry, subject)
            gid = best_value(recs, "storey.global_id") or subject["ref"].split(":", 1)[-1]
            names = [n for n in (best_value(recs, "storey.name"), best_value(recs, "storey.long_name")) if n]
            bldg = best_value(recs, "building.id")
            model.append({"gid": gid, "names": names, "elevation_m": best_value(recs, "storey.elevation_m"),
                          "building": str(bldg).strip() if bldg else None,
                          "records": recs, "entry": entry, "subject": subject})
        # Rank elevations independently per building when a model spans multiple buildings.
        by_bldg: dict[str | None, list[dict[str, Any]]] = {}
        for s in model:
            by_bldg.setdefault(s["building"], []).append(s)
        by_elev: dict[str, str] = {}
        for group_storeys in by_bldg.values():
            by_elev.update(_elevation_codes(group_storeys))
        for s in model:
            by_name = None
            for name in s["names"]:
                parsed = card_check.parse_level_label(name, convention=convention)
                conf_ok = parsed.get("confidence") == "high" or (
                    convention == "us" and parsed.get("rule") == "word.upper_ordinal_en"
                )
                if parsed.get("code") and not parsed.get("ambiguous") and conf_ok:
                    by_name = parsed["code"]
                    break
            by_rank = by_elev.get(s["gid"])
            own_key = f"storey:gid:{s['gid']}"
            if by_name and by_rank and by_name != by_rank:
                code = decided.get(own_key)
                if not code:
                    issues.append({"kind": "storey_level", "entity": own_key, "tool": entry["converter"],
                                   "filename": entry["card"]["source"]["filename"], "storey": s["names"][0] if s["names"] else s["gid"],
                                   "values": {"name rule": by_name, "elevation rule": by_rank}})
                confidence, rule = ("high", "decided") if code else (None, "conflict")
            elif by_name or by_rank:
                code = by_name or by_rank
                confidence = "high" if by_name and by_rank else "medium"
                rule = "name+elevation" if by_name and by_rank else ("name" if by_name else "elevation")
            else:
                code, confidence, rule = None, None, "none"
            if code and s["building"]:
                key = f"storey:{s['building']}/{code}"
            elif code:
                key = f"storey:{code}"
            else:
                key = own_key
            gid_to_key[s["gid"]] = key
            group = groups.setdefault(key, {"key": key, "level_code": code, "building": s["building"], "members": [], "records": [], "rules": []})
            group["members"].append(s["gid"])
            group["records"].extend(s["records"])
            group["rules"].append({"global_id": s["gid"], "rule": rule, "confidence": confidence,
                                   "name_rule": by_name, "elevation_rule": by_rank})
    for g in groups.values():
        g["members"] = sorted(set(g["members"]))
    return {"groups": groups, "gid_to_key": gid_to_key, "issues": issues}
