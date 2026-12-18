# SPDX-License-Identifier: Apache-2.0
"""Build and write `_orchestrator/registry.json` (`haparchida.registry/1`).

The registry is a view, never a source: observed claims stay as they are
(RULES 2), and the resolved value of each key sits next to them. It is written
sorted, with indent 2 and a trailing newline, and only when its content changed,
so a second `sync` on unchanged inputs leaves it byte-identical.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

from .. import __version__
from ..adapters import HUB_TOOL
from ..contract import card_check
from ..kit_tools import CANONICAL_KIT
from ..monitor.collect import has_shape
from ..monitor.questions import answer_options, decide_command, latest_decisions, question_id
from ..project_profile import load_project_profile
from . import levels, match, spaces
from .claims import best_value, subject_records, subjects_of
from .reconcile import HUB, ISSUE_KEYS, resolve_entity

REGISTRY_FILE = "registry.json"
REVISION_KEYS = {k for k, spec in card_check.vocab()["claim_keys"].items() if "revision" in spec["subjects"]}
EPOCH = "1970-01-01T00:00:00Z"


def registry_path(ws: Any):
    return ws.orchestrator_dir / REGISTRY_FILE


# what the hub and its MCP tools read from the file; a file edited by hand that differs counts as unreadable
_OPTION = {"value": object, "label": object}
_SHAPE = {
    "cards": [{}],
    "entities": [{"key": str, "type": str, "resolved": {}, "claims": [{}]}],
    "open_questions": [{"kind": str, "severity": str, "seen_at": str, "values": [_OPTION], "flag_options": [_OPTION]}],
}


def _has_registry_shape(data: Any) -> bool:
    if not isinstance(data, dict) or data.get("schema") != card_check.REGISTRY_SCHEMA_ID or not has_shape(data, _SHAPE):
        return False
    return all(
        isinstance(e, dict) and isinstance(e.get("key"), str) and all(isinstance(v, dict) for v in (e.get("resolved") or {}).values())
        for e in data.get("entities") or []
    )


def load_registry(ws: Any) -> dict[str, Any] | None:
    path = registry_path(ws)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not _has_registry_shape(data):
        return None
    for entity in data.get("entities") or []:
        if "key_raw" in entity:
            entity["key"] = entity.pop("key_raw")
    return data


def _file_entity(entity: dict[str, Any]) -> dict[str, Any]:
    """The contract's context schema allows no white space in an entity key (the converters refuse the whole file),
    so the file writes it as `%20` and so on, next to the exact key in `key_raw`."""
    key = entity["key"]
    file_key = re.sub(r"\s", lambda m: "".join(f"%{b:02X}" for b in m.group().encode("utf-8")), key)
    return entity if file_key == key else {**entity, "key": file_key, "key_raw": key}


def registry_text(registry: dict[str, Any]) -> str:
    on_disk = {**registry, "entities": [_file_entity(e) for e in registry.get("entities") or []]}
    return json.dumps(on_disk, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


# --------------------------------------------------------------------------- questions from link and storey issues
def _issue_flag(issue: dict[str, Any]) -> dict[str, Any]:
    kind = issue["kind"]
    source = f"{issue['tool']}:{issue['filename']}"
    if kind in {"ambiguous_match", "possible_match"}:
        values = [{"label": "Container", "value": c, "source": f"tier {issue['tier']}"} for c in issue["candidates"]]
        flag = {
            "kind": kind, "source": source, "key": issue["subject_ref"], "values": values,
            "title": f"Which container is {issue['filename']}?",
            "text": ("More than one container fits this file." if kind == "ambiguous_match"
                     else f"No container is called {issue.get('container_id')}; a similar one exists."),
            "options": [{"value": "no_match", "label": "None of them"}],
            "values_are_choices": True,
        }
        if len(values) < 2:
            flag["options"] = [{"value": v["value"], "label": v["value"]} for v in values] + flag["options"]
    elif kind == "changed_content":
        flag = {
            "kind": kind, "source": source, "key": issue["subject_ref"],
            "values": [{"label": "CDE register", "value": str(issue["known_sha256"])[:12], "source": issue["container"]},
                       {"label": "File", "value": str(issue["sha256"])[:12], "source": issue["filename"]}],
            "title": f"{issue['filename']}: same name as in the CDE, other content",
            "text": "The file name matches a CDE revision but the content hash differs. Is it the same document?",
            "options": [{"value": "same_document", "label": "Same document, new content: keep the link"},
                        {"value": "different_document", "label": "A different document: remove the link"}],
            "values_are_choices": False,
        }
    elif kind == "identical_files":
        values = [{"label": name, "value": f"container:{cid}", "source": f"sha256 {str(issue['sha256'])[:12]}"}
                  for name, cid in issue["files"]]
        flag = {
            "kind": kind, "source": source, "key": "identical_files", "values": values,
            "title": f"{len(values)} files have the same content: {', '.join(n for n, _c in issue['files'])}",
            "text": ("These files are byte-identical but filed under different containers. Is it the same document "
                     "in each container, or should only one file be used?"),
            "options": [{"value": "keep_all", "label": "Same document in each container: keep all links"}]
                       + [{"value": f"only:{name}", "label": f"Use only {name}"} for name, _c in issue["files"]],
            "values_are_choices": False,
        }
    elif kind == "cross_storey_room_match":
        draw_val = f"{issue['drawing_key']}" + (f" ({issue['drawing_area']} m2)" if issue.get("drawing_area") is not None else "")
        ifc_val = f"{issue['ifc_key']}" + (f" ({issue['ifc_area']} m2)" if issue.get("ifc_area") is not None else "")
        flag = {
            "kind": kind, "source": issue["drawing_key"], "key": "level_code",
            "values": [
                {"label": "Drawing", "value": draw_val, "source": issue["drawing_source"]},
                {"label": "IFC model", "value": ifc_val, "source": issue["ifc_source"]},
            ],
            "title": f"Room {issue['number']} appears on different levels in drawing vs. IFC",
            "text": (f"Drawing room {issue['drawing_key']} has no IFC space on that level, while IFC has "
                     f"{issue['ifc_key']} with the same room number. Are they the same room?"),
            "options": [
                {"value": "same_room", "label": f"Same room: merge into {issue['ifc_key']}"},
                {"value": "different_rooms", "label": "Different rooms: keep separate"},
            ],
            "values_are_choices": False,
        }
    else:  # storey_level
        values = [{"label": label, "value": code, "source": issue["filename"]} for label, code in sorted(issue["values"].items())]
        flag = {
            "kind": kind, "source": issue["entity"], "key": "level_code", "values": values,
            "title": f"Level code of storey {issue['storey']}",
            "text": "The storey name and the elevation order give different level codes. Which one is right?",
            "options": [], "values_are_choices": True,
        }
    flag.update({"tool": HUB, "severity": "warning", "subject": issue.get("container") or issue.get("entity") or issue["subject_ref"]})
    flag["id"] = question_id(flag["kind"], flag["source"], flag["key"], flag["values"])
    return flag


def _is_older_revision(key: str, containers: dict[str, dict[str, Any]]) -> bool:
    """True for `revision:<container>/<rev>` when the CDE's current revision of that container is another one."""
    cid, _sep, rev = key.split(":", 1)[1].rpartition("/")
    current = (containers.get(cid) or {}).get("current_revision")
    return bool(cid and current and rev.upper() != str(current).upper())


def _status_history_flag(cid: str, revs: list[str], entities: list[dict[str, Any]]) -> dict[str, Any]:
    by_key = {e["key"]: e for e in entities}
    values = []
    for rkey in revs:
        for key in sorted(ISSUE_KEYS):
            item = by_key[rkey]["resolved"].get(key) or {}
            if item.get("state") == "historical":
                shown = " / ".join(f"{v['label']}: {v['value']}" for v in item.get("values") or [])
                values.append({"label": f"{rkey.rsplit('/', 1)[1]} {key}", "value": shown, "source": rkey})
    flag = {
        "kind": "status_history", "source": f"container:{cid}", "key": "status_history", "values": values,
        "title": f"{len(revs)} older revisions of {cid} show another status than the register",
        "text": ("The sheets of several older revisions show a status that differs from the register. Check the "
                 "issue history in the CDE (transmittals, delivery list): is the register's history correct?"),
        "options": [{"value": "history_correct", "label": "The register's history is correct"},
                    {"value": "register_needs_correction", "label": "The register needs a correction"}],
        "values_are_choices": False, "tool": HUB, "severity": "warning", "subject": f"container:{cid}",
    }
    flag["id"] = question_id(flag["kind"], flag["source"], flag["key"], flag["values"])
    return flag


def _georeferencing_flags(usable: list[dict[str, Any]], seen_at: dict[str, str]) -> list[dict[str, Any]]:
    """Detect CRS, vertical datum, or map-conversion coordinate mismatches across federated IFC models."""
    by_key: dict[str, list[tuple[str, Any, str]]] = {}
    for entry in usable:
        if entry.get("converter") != "haparchida-ifc-json":
            continue
        fname = entry["card"]["source"]["filename"]
        cid = entry["card_id"]
        for subj in entry["card"].get("subjects") or []:
            if subj.get("type") != "container":
                continue
            for cl in subj.get("claims") or []:
                k = cl.get("key")
                if k in ("geo.crs_epsg", "geo.vertical_datum", "geo.eastings", "geo.northings", "geo.orthogonal_height_m"):
                    by_key.setdefault(k, []).append((fname, cl.get("value"), seen_at.get(cid, "")))

    out: list[dict[str, Any]] = []
    for k in ("geo.crs_epsg", "geo.vertical_datum"):
        obs = by_key.get(k) or []
        distinct = sorted({str(v) for _f, v, _t in obs if v is not None})
        if len(distinct) >= 2:
            values = [{"label": f, "value": str(v), "source": f} for f, v, _t in sorted(obs)]
            flag = {
                "kind": "georeferencing_mismatch",
                "source": "site:project",
                "key": k,
                "values": values,
                "title": f"Federated IFC models disagree on {k}",
                "text": (
                    f"Models in this project declare conflicting {k} values ({', '.join(distinct)}). "
                    "Confirm the authoritative project coordinate reference system / vertical datum."
                ),
                "options": [{"value": d, "label": f"Authoritative {k}: {d}"} for d in distinct],
                "values_are_choices": False,
                "tool": HUB,
                "severity": "warning",
                "subject": "site:project",
                "seen_at": max((t for _f, _v, t in obs), default=""),
            }
            flag["id"] = question_id(flag["kind"], flag["source"], flag["key"], flag["values"])
            out.append(flag)

    for k in ("geo.eastings", "geo.northings", "geo.orthogonal_height_m"):
        obs = [(f, float(v), t) for f, v, t in (by_key.get(k) or []) if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if len(obs) >= 2:
            vals = [v for _f, v, _t in obs]
            if max(vals) - min(vals) > 0.05:
                values = [{"label": f, "value": f"{v} m", "source": f} for f, v, _t in sorted(obs)]
                flag = {
                    "kind": "georeferencing_mismatch",
                    "source": "site:project",
                    "key": k,
                    "values": values,
                    "title": f"Federated IFC models have {round(max(vals) - min(vals), 3)} m offset on {k}",
                    "text": (
                        f"Models declare different IfcMapConversion {k} coordinates exceeding the 0.05 m tolerance. "
                        "Verify shared base point alignment before clash detection or permit submission."
                    ),
                    "options": [{"value": str(v), "label": f"Use {f}: {v} m"} for f, v, _t in sorted(obs)],
                    "values_are_choices": False,
                    "tool": HUB,
                    "severity": "warning",
                    "subject": "site:project",
                    "seen_at": max((t for _f, _v, t in obs), default=""),
                }
                flag["id"] = question_id(flag["kind"], flag["source"], flag["key"], flag["values"])
                out.append(flag)
    return out


def _decision_value(latest: dict[str, dict[str, Any]], qid: str) -> str | None:
    d = latest.get(qid)
    if d and not d.get("dismissed") and d.get("value") is not None:
        return str(d["value"])
    return None


# --------------------------------------------------------------------------- build
def build_registry(ws: Any, entries: list[dict[str, Any]], decisions: list[dict[str, Any]],
                   generated_at: str | None = None) -> dict[str, Any]:
    latest = latest_decisions(decisions)
    usable = [e for e in entries if e["state"] == "ok"]
    seen_at = {e["card_id"]: e.get("generated_at") or "" for e in usable}
    flags: list[dict[str, Any]] = []

    # links
    containers = match.containers_from(usable)
    linking = match.link_artifacts(usable, containers)
    links = list(linking["links"])
    for issue in linking["issues"]:
        flag = _issue_flag(issue)
        flag["seen_at"] = seen_at.get(issue["card_id"])
        flags.append(flag)
        chosen = _decision_value(latest, flag["id"])
        if issue["kind"] in {"ambiguous_match", "possible_match"} and chosen and chosen in containers:
            links.append({"card_id": issue["card_id"], "tool": issue["tool"], "filename": issue["filename"],
                          "subject_ref": issue["subject_ref"], "container": f"container:{chosen}", "revision": None,
                          "tier": "decided", "confidence": "exact", "question_id": flag["id"]})
        if issue["kind"] == "changed_content" and chosen == "different_document":
            links = [lk for lk in links if not (lk["card_id"] == issue["card_id"] and lk["subject_ref"] == issue["subject_ref"])]
            linking["unmatched_artifacts"].append({"card_id": issue["card_id"], "tool": issue["tool"], "filename": issue["filename"],
                                                   "reason": "your decision: a different document"})
    # twin files: the same content under other names, registered in other containers
    twins = match.twin_links(entries, containers, links)
    links.extend(twins["links"])
    for issue in twins["issues"]:
        flag = _issue_flag(issue)
        flag["seen_at"] = seen_at.get(issue["card_id"])
        flags.append(flag)
        chosen = _decision_value(latest, flag["id"])
        if chosen and chosen.startswith("only:"):
            keep = chosen.split(":", 1)[1]
            links = [lk for lk in links if lk["card_id"] != issue["card_id"] or lk["filename"] == keep]
    linked_cards = {lk["card_id"] for lk in links}
    unmatched_artifacts = [u for u in linking["unmatched_artifacts"] if u["card_id"] not in linked_cards]
    linked_containers = {lk["container"] for lk in links}
    unmatched_containers = sorted(f"container:{k}" for k in containers if f"container:{k}" not in linked_containers)

    # records per entity
    by_card = {e["card_id"]: e for e in usable}
    entity_records: dict[str, list[dict[str, Any]]] = {}
    entity_type: dict[str, str] = {}
    entity_links: dict[str, list[dict[str, Any]]] = {}
    entity_revisions: dict[str, set[str]] = {}

    def put(key: str, type_: str, recs: list[dict[str, Any]]) -> None:
        entity_records.setdefault(key, []).extend(recs)
        entity_type[key] = type_

    for entry in usable:
        if entry["converter"] != match.CDE_CONVERTER:
            continue
        relations = {r["from"]: r["to"] for r in entry["card"].get("relations") or [] if r.get("rel") == "revision_of"}
        for subject in subjects_of(entry, "container"):
            put(subject["ref"], "container", subject_records(entry, subject))
        for subject in subjects_of(entry, "revision"):
            put(subject["ref"], "revision", subject_records(entry, subject))
            if subject["ref"] in relations:
                entity_revisions.setdefault(relations[subject["ref"]], set()).add(subject["ref"])

    not_current: set[str] = set()
    for lk in links:
        entry = by_card[lk["card_id"]]
        subject = next((s for s in entry["card"]["subjects"] if s["ref"] == lk["subject_ref"]), None)
        recs = subject_records(entry, subject) if subject else []
        cid = lk["container"].split(":", 1)[1]
        current = containers.get(cid, {}).get("current_revision")
        rev = lk.get("revision") or next((r["value"] for r in recs if r["key"] == "revision"), None)
        rev = str(rev).upper() if rev else None
        entity_links.setdefault(lk["container"], []).append({k: v for k, v in lk.items() if k != "container"})
        if lk.get("twin_of"):
            continue  # a twin file: the link only; the kept card's claims describe the other file name
        if current and rev and rev != str(current).upper():
            not_current.add(lk["card_id"])
            rkey = f"revision:{cid}/{rev}"
            # the register may write the same revision in lower case: one revision, one entity
            rkey = next((k for k in sorted(entity_revisions.get(lk["container"], set())) if k.upper() == rkey.upper()), rkey)
            put(rkey, "revision", [r for r in recs if r["key"] in REVISION_KEYS])
            entity_revisions.setdefault(lk["container"], set()).add(rkey)
        else:
            put(lk["container"], "container", recs)

    # storeys (decisions need the question IDs, so two passes)
    profile = load_project_profile(getattr(ws, "root", None))
    level_convention = str(profile.get("storey_numbering_convention") or "european")
    first = levels.storeys(usable, {}, convention=level_convention)
    decided_levels = {}
    for issue in first["issues"]:
        flag = _issue_flag(issue)
        chosen = _decision_value(latest, flag["id"])
        if chosen:
            decided_levels[issue["entity"]] = chosen
    storeys = levels.storeys(usable, decided_levels, convention=level_convention) if decided_levels else first
    for issue in first["issues"]:
        flag = _issue_flag(issue)
        flag["seen_at"] = seen_at.get(next((e["card_id"] for e in usable if e["card"]["source"]["filename"] == issue["filename"]), ""))
        flags.append(flag)
    for key, group in storeys["groups"].items():
        put(key, "storey", group["records"])

    # spaces
    current_cards = {e["card_id"] for e in usable} - not_current
    card_level: dict[str, str] = {}
    for lk in links:
        recs = entity_records.get(lk["container"], [])
        level = best_value([r for r in recs if r["tool"] == match.CDE_CONVERTER], "level_code") or best_value(recs, "level_code")
        if level:
            card_level[lk["card_id"]] = str(level)
    space_first = spaces.spaces(usable, storeys["gid_to_key"], current_cards, card_level)
    decided_cross_storey: dict[str, str] = {}
    for issue in space_first["issues"]:
        flag = _issue_flag(issue)
        chosen = _decision_value(latest, flag["id"])
        if chosen:
            decided_cross_storey[issue["drawing_key"]] = chosen
    space_result = spaces.spaces(usable, storeys["gid_to_key"], current_cards, card_level, decided_cross_storey) if decided_cross_storey else space_first
    for issue in space_first["issues"]:
        flag = _issue_flag(issue)
        flag["seen_at"] = seen_at.get(next((e["card_id"] for e in usable if e["card"]["source"]["filename"] == issue["filename"]), ""))
        flags.append(flag)
    for key, group in space_result["groups"].items():
        put(key, "space", group["records"])

    # first-class BCF issues and IDS/LOIN/SHACL validation checks across all usable cards
    for entry in usable:
        card = entry["card"]
        rels_by_from: dict[str, list[dict[str, Any]]] = {}
        for rel in card.get("relations") or []:
            rels_by_from.setdefault(rel["from"], []).append(rel)
        for stype in ("issue", "validation_check"):
            for subject in subjects_of(entry, stype):
                ref = subject["ref"]
                recs = subject_records(entry, subject)
                put(ref, stype, recs)
                seen_rel_targets: set[tuple[str, str]] = set()
                for rel in rels_by_from.get(ref, []):
                    pair = (str(rel["rel"]), str(rel["to"]))
                    if pair in seen_rel_targets:
                        continue
                    seen_rel_targets.add(pair)
                    entity_links.setdefault(ref, []).append({
                        "card_id": entry["card_id"],
                        "tool": entry["converter"],
                        "filename": card["source"]["filename"],
                        "subject_ref": ref,
                        "rel": rel["rel"],
                        "to": rel["to"],
                        "tier": "relation",
                        "confidence": "exact",
                    })
                if stype == "validation_check":
                    target_c = best_value(recs, "x.validation.target_container")
                    if target_c and ("validates", str(target_c)) not in seen_rel_targets:
                        seen_rel_targets.add(("validates", str(target_c)))
                        entity_links.setdefault(ref, []).append({
                            "card_id": entry["card_id"],
                            "tool": entry["converter"],
                            "filename": card["source"]["filename"],
                            "subject_ref": ref,
                            "rel": "validates",
                            "to": str(target_c),
                            "tier": "relation",
                            "confidence": "high",
                        })

    # resolve
    entities = []
    historical_by_container: dict[str, list[str]] = {}
    for key in sorted(entity_records):
        historical = entity_type[key] == "revision" and _is_older_revision(key, containers)
        resolved, conflict_flags = resolve_entity(key, entity_records[key], latest, seen_at, historical=historical)
        flags.extend(conflict_flags)
        if any(v["state"] == "historical" for v in resolved.values()):
            historical_by_container.setdefault(key.split(":", 1)[1].rsplit("/", 1)[0], []).append(key)
        extra: dict[str, Any] = {}
        if entity_type[key] == "storey":
            g = storeys["groups"][key]
            extra = {"members": g["members"], "level_rules": sorted(g["rules"], key=lambda r: r["global_id"])}
        elif entity_type[key] == "space":
            g = space_result["groups"][key]
            extra = {"members": g["members"], "matches": sorted(g["matches"], key=lambda m: m["member"])}
        entities.append({
            "key": key,
            "type": entity_type[key],
            "resolved": resolved,
            "claims": sorted(entity_records[key], key=lambda r: (r["key"], r["claim_id"])),
            "links": sorted(entity_links.get(key, []), key=lambda lk: (lk["card_id"], lk["subject_ref"], str(lk.get("to") or ""))),
            "revisions": sorted(entity_revisions.get(key, set())),
            "open_items": sorted({v["question_id"] for v in resolved.values() if v.get("question_id") and v["state"] == "conflict"}),
            **extra,
        })

    # older revisions whose sheets show another status than the register: warn when it repeats
    for cid, revs in sorted(historical_by_container.items()):
        if len(revs) >= 2:
            flags.append(_status_history_flag(cid, sorted(revs), entities))

    # federated multi-model georeferencing alignment check (CRS / vertical datum / map-conversion offset)
    flags.extend(_georeferencing_flags(usable, seen_at))

    # failed IDS / LOIN / SHACL validation checks surface as open questions
    for ent in entities:
        if ent["type"] != "validation_check":
            continue
        res = ent["resolved"]
        if (res.get("validation.status") or {}).get("value") == "fail":
            std = str((res.get("validation.standard") or {}).get("value") or "validation")
            rule = str((res.get("validation.rule_id") or {}).get("value") or ent["key"])
            src_fname = (ent["claims"][0].get("source_filename") or ent["claims"][0].get("filename") or ent["key"]) if ent.get("claims") else ent["key"]
            vflag = {
                "kind": "validation_failure",
                "source": ent["key"],
                "key": "validation.status",
                "values": [{"label": std.upper(), "value": f"fail ({rule})", "source": src_fname}],
                "title": f"{std.upper()} validation failed: {rule}",
                "text": (
                    f"Deterministic {std.upper()} specification '{rule}' reported status=fail. "
                    "Fix the authoring model/deliverable or record a formal waiver decision."
                ),
                "options": [
                    {"value": "fix_in_model", "label": "Fix in authoring model and re-validate"},
                    {"value": "request_waiver", "label": "Request Appointing Party waiver"},
                    {"value": "false_positive", "label": "Mark rule check as false positive"},
                ],
                "values_are_choices": False,
                "tool": HUB,
                "severity": "error",
                "subject": ent["key"],
                "seen_at": max((seen_at.get(c.get("card_id", ""), "") for c in ent.get("claims") or []), default=""),
            }
            vflag["id"] = question_id(vflag["kind"], vflag["source"], vflag["key"], vflag["values"])
            flags.append(vflag)

    # questions with their state
    questions = []
    seen_ids = set()
    for flag in flags:
        if flag["id"] in seen_ids:
            continue
        seen_ids.add(flag["id"])
        d = latest.get(flag["id"])
        state = "open" if d is None else ("dismissed" if d.get("dismissed") else "decided")
        q = {**flag, "state": state, "flag_options": flag.get("options") or [], "options": answer_options(flag),
             "decide_command": decide_command(flag["id"])}
        if d:
            q["decision"] = {"decision_id": d.get("decision_id"), "value": d.get("value"), "dismissed": bool(d.get("dismissed")), "at": d.get("at")}
        questions.append(q)
    questions.sort(key=lambda q: (q["state"] != "open", q["kind"], q["source"], q["key"], q["id"]))

    stamps = [e.get("generated_at") or "" for e in usable] + [str(d.get("at") or "") for d in latest.values()]
    stamp = generated_at or max([s for s in stamps if s] or [EPOCH])
    states = Counter(v["state"] for ent in entities for v in ent["resolved"].values())
    cards = [{k: v for k, v in e.items() if k != "card"} for e in entries]
    cards.sort(key=lambda c: (c["producer_kind"], c["converter"], str(c.get("path") or c.get("native")), str(c["card_id"])))
    return {
        "schema": card_check.REGISTRY_SCHEMA_ID,
        "producer": {"tool": HUB_TOOL, "version": __version__, "schema": card_check.REGISTRY_SCHEMA_ID, "generated_at": stamp},
        "generated_at": stamp,
        "workspace": ws.name,
        "contract_kit_sha256": card_check.kit_hash(CANONICAL_KIT),
        "llm": "off",
        "cards": cards,
        "entities": entities,
        "open_questions": questions,
        "unmatched": {
            "artifacts": sorted(unmatched_artifacts, key=lambda u: (u["tool"], u["filename"], u["card_id"])),
            "containers": unmatched_containers,
            "rooms_from_older_revisions": sorted(space_result["skipped"], key=lambda s: s["member"]),
        },
        "stats": {
            "cards": dict(sorted(Counter(c["state"] for c in cards).items())),
            "cards_by_kind": dict(sorted(Counter(c["producer_kind"] for c in cards if c["state"] == "ok").items())),
            "entities": dict(sorted(Counter(e["type"] for e in entities).items())),
            "links": dict(sorted(Counter(lk["tier"] for lk in links).items())),
            "keys": dict(sorted(states.items())),
            "questions": dict(sorted(Counter(q["state"] for q in questions).items())),
        },
    }


def write_registry(ws: Any, registry: dict[str, Any]) -> bool:
    """Write the registry when its content changed. Returns True when written."""
    path = registry_path(ws)
    text = registry_text(registry)
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return True
