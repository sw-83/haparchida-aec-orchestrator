# SPDX-License-Identifier: Apache-2.0
"""Unified ISO 21597 ICDD (`.icdd` ZIP) and BOT/ICDD JSON-LD exporter for `_orchestrator/registry.json`.

Reads `_orchestrator/registry.json` and emits:
  - ISO 21597-1/-2 `.icdd` archive (`index.rdf` + `Payload triples/links.rdf`) with
    directed `ls:DirectedBinaryLink` entries linking containers, artifacts, spaces,
    storeys, BCF issues, and validation checks.
  - Unified W3C BOT + ISO 21597 ICDD JSON-LD graph (`@context` + `@graph`).

Standard library only (Python >= 3.10).
"""

from __future__ import annotations

import json
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from .monitor.collect import Workspace
from .sync.registry import load_registry

NS_RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
NS_CT = "https://standards.iso.org/iso/21597/-1/ed-1/en/Container#"
NS_LS = "https://standards.iso.org/iso/21597/-1/ed-1/en/Linkset#"
NS_BOT = "https://w3id.org/bot#"
NS_HAP = "https://github.com/sw-83/haparchida-aec-orchestrator/vocab#"


def _uri_slug(raw: str) -> str:
    return urllib.parse.quote(raw, safe="._-:")


def _indent_xml(elem: ET.Element) -> str:
    ET.indent(elem, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(elem, encoding="unicode") + "\n"


def _approved_claims(ent: dict[str, Any]) -> dict[str, Any]:
    """Resolved claims without local-AI proposals the user has not approved yet.

    Proposals stay visible in `hap:resolved` with their state, but never place a storey or a space.
    """
    return {
        k: v for k, v in (ent.get("resolved") or {}).items()
        if not str((v or {}).get("state") or "").startswith("proposed")
    }


def _storey_scope_and_level(ent: dict[str, Any]) -> tuple[str | None, str | None]:
    """Return `(building_id, level_code)` for a storey entity from its key or resolved claims."""
    res = _approved_claims(ent)
    bldg = (res.get("building.id") or {}).get("value")
    bldg_s = str(bldg).strip() if bldg else None
    lvl = (res.get("level_code") or {}).get("value")
    if lvl:
        return bldg_s, str(lvl).strip()
    key = str(ent.get("key") or "")
    if key.startswith("storey:") and not key.startswith("storey:gid:"):
        rest = key.split(":", 1)[1]
        if "/" in rest:
            kbldg, klvl = rest.rsplit("/", 1)
            return bldg_s or kbldg, klvl
        return bldg_s, rest
    return bldg_s, None


def _space_scope_and_level(ent: dict[str, Any]) -> tuple[str | None, str | None]:
    """Return `(building_id, level_code)` for a space entity from its key or resolved claims."""
    res = _approved_claims(ent)
    bldg = (res.get("building.id") or {}).get("value")
    bldg_s = str(bldg).strip() if bldg else None
    lvl = (res.get("level_code") or {}).get("value")
    if lvl:
        return bldg_s, str(lvl).strip()
    key = str(ent.get("key") or "")
    if key.startswith("space:") and not key.startswith("space:gid:"):
        rest = key.split(":", 1)[1]
        parts = rest.split("/")
        if len(parts) == 2 and parts[0] != "?":
            return bldg_s, parts[0]
        if len(parts) >= 3 and parts[1] != "?":
            return bldg_s or parts[0], parts[1]
    return bldg_s, None


def build_jsonld(registry: dict[str, Any]) -> dict[str, Any]:
    """Build a unified BOT + ISO 21597 ICDD + haparchida JSON-LD document from a registry."""
    ws_name = str(registry.get("workspace") or "project")
    base_uri = f"urn:haparchida:{_uri_slug(ws_name)}:"

    graph: list[dict[str, Any]] = []
    entities = registry.get("entities") or []

    # Collect per-building nodes and storey -> spaces membership
    buildings: dict[str, dict[str, Any]] = {}

    def _get_building(bldg_id: str | None) -> dict[str, Any]:
        slug = bldg_id or "default"
        if slug not in buildings:
            node: dict[str, Any] = {
                "@id": base_uri + f"building:{_uri_slug(slug)}",
                "@type": ["bot:Building"],
                "bot:hasStorey": [],
            }
            if bldg_id:
                node["hap:buildingId"] = bldg_id
            buildings[slug] = node
        return buildings[slug]

    storey_spaces: dict[str, list[str]] = {}
    storey_by_scope: dict[tuple[str | None, str], str] = {}
    storey_by_level_fallback: dict[str, str] = {}
    for ent in entities:
        if ent.get("type") == "storey":
            bldg_s, lvl = _storey_scope_and_level(ent)
            ent_id = base_uri + _uri_slug(ent["key"])
            _get_building(bldg_s)["bot:hasStorey"].append(ent_id)
            if lvl:
                storey_by_scope[(bldg_s, lvl)] = ent["key"]
                storey_by_level_fallback.setdefault(lvl, ent["key"])

    if not buildings:
        _get_building(None)

    for ent in entities:
        if ent.get("type") == "space":
            bldg_s, lvl = _space_scope_and_level(ent)
            if lvl:
                target_storey = storey_by_scope.get((bldg_s, lvl)) or storey_by_level_fallback.get(lvl)
                if target_storey:
                    storey_spaces.setdefault(target_storey, []).append(base_uri + _uri_slug(ent["key"]))

    building_nodes = [buildings[k] for k in sorted(buildings)]
    project_node: dict[str, Any] = {
        "@id": base_uri + "site",
        "@type": ["bot:Site", "icdd:ContainerDescription"],
        "hap:workspace": ws_name,
        "hap:generatedAt": registry.get("generated_at"),
        "bot:hasBuilding": [b["@id"] for b in building_nodes],
    }
    graph.append(project_node)
    graph.extend(building_nodes)

    type_map = {
        "container": ["icdd:Document", "hap:InformationContainer"],
        "revision": ["icdd:Document", "hap:ContainerRevision"],
        "storey": ["bot:Storey"],
        "space": ["bot:Space"],
        "issue": ["hap:BcfIssue"],
        "validation_check": ["hap:ValidationCheck"],
        "site": ["bot:Site"],
        "building": ["bot:Building"],
        "facility": ["bot:Building"],
    }

    for ent in entities:
        key = str(ent.get("key") or "")
        etype = str(ent.get("type") or "other")
        node: dict[str, Any] = {
            "@id": base_uri + _uri_slug(key),
            "@type": type_map.get(etype, ["hap:Entity"]),
            "hap:entityKey": key,
            "hap:resolved": {
                k: {"value": v.get("value"), "state": v.get("state")}
                for k, v in sorted((ent.get("resolved") or {}).items())
            },
        }
        if etype == "storey" and key in storey_spaces:
            node["bot:hasSpace"] = sorted(storey_spaces[key])
        if ent.get("links"):
            node["icdd:links"] = [
                {
                    "tool": lk.get("tool"),
                    "filename": lk.get("filename"),
                    "tier": lk.get("tier"),
                    "rel": lk.get("rel"),
                    "to": (base_uri + _uri_slug(lk["to"])) if lk.get("to") else None,
                }
                for lk in ent["links"]
            ]
        if ent.get("revisions"):
            node["hap:revisions"] = [base_uri + _uri_slug(r) for r in ent["revisions"]]
        graph.append(node)

    return {
        "@context": {
            "bot": NS_BOT,
            "icdd": NS_CT,
            "ls": NS_LS,
            "hap": NS_HAP,
            "xsd": "http://www.w3.org/2001/XMLSchema#",
        },
        "@graph": graph,
    }


def _build_icdd_xml(registry: dict[str, Any]) -> tuple[str, str]:
    """Return `(index_rdf_xml, links_rdf_xml)` per ISO 21597-1/-2."""
    ET.register_namespace("rdf", NS_RDF)
    ET.register_namespace("ct", NS_CT)
    ET.register_namespace("ls", NS_LS)

    ws_name = str(registry.get("workspace") or "project")
    base = f"urn:haparchida:{_uri_slug(ws_name)}/"

    # 1. index.rdf
    idx_root = ET.Element(f"{{{NS_RDF}}}RDF")
    desc = ET.SubElement(idx_root, f"{{{NS_CT}}}ContainerDescription", {f"{{{NS_RDF}}}about": base + "container"})
    ET.SubElement(desc, f"{{{NS_CT}}}description").text = f"haparchida ISO 21597 ICDD container for {ws_name}"
    ET.SubElement(desc, f"{{{NS_CT}}}versionID").text = "1"
    ET.SubElement(desc, f"{{{NS_CT}}}conformanceIndicator").text = "ICDD-Part1-Container"

    doc_ids: dict[str, str] = {}
    for i, card in enumerate(registry.get("cards") or []):
        if card.get("state") != "ok":
            continue
        src = card.get("source") or {}
        fname = str(src.get("filename") or f"doc_{i}")
        doc_uri = base + f"doc/{i}_{_uri_slug(fname)}"
        doc_ids[str(card.get("card_id") or fname)] = doc_uri
        doc_el = ET.SubElement(desc, f"{{{NS_CT}}}containsDocument")
        ext = ET.SubElement(doc_el, f"{{{NS_CT}}}ExternalDocument", {f"{{{NS_RDF}}}about": doc_uri})
        ET.SubElement(ext, f"{{{NS_CT}}}name").text = fname
        ET.SubElement(ext, f"{{{NS_CT}}}filetype").text = Path(fname).suffix.lstrip(".") or "json"
        if src.get("sha256"):
            ET.SubElement(ext, f"{{{NS_CT}}}checksum").text = str(src["sha256"])

    ls_ref = ET.SubElement(desc, f"{{{NS_CT}}}containsLinkset")
    ls_node = ET.SubElement(ls_ref, f"{{{NS_CT}}}Linkset", {f"{{{NS_RDF}}}about": base + "linkset/main"})
    ET.SubElement(ls_node, f"{{{NS_CT}}}filename").text = "Payload triples/links.rdf"

    # 2. Payload triples/links.rdf
    ls_root = ET.Element(f"{{{NS_RDF}}}RDF")
    linkset = ET.SubElement(ls_root, f"{{{NS_LS}}}LinkSet", {f"{{{NS_RDF}}}about": base + "linkset/main"})

    link_idx = 0

    def _add_directed_link(from_doc: str, from_id: str, to_doc: str, to_id: str, label: str) -> None:
        nonlocal link_idx
        link_idx += 1
        has_link = ET.SubElement(linkset, f"{{{NS_LS}}}hasLink")
        link = ET.SubElement(has_link, f"{{{NS_LS}}}DirectedBinaryLink", {f"{{{NS_RDF}}}about": f"{base}link/{link_idx}"})
        ET.SubElement(link, f"{{{NS_CT}}}description").text = label

        f_wrap = ET.SubElement(link, f"{{{NS_LS}}}hasFromLinkElement")
        f_el = ET.SubElement(f_wrap, f"{{{NS_LS}}}LinkElement", {f"{{{NS_RDF}}}about": f"{base}link/{link_idx}/from"})
        ET.SubElement(f_el, f"{{{NS_LS}}}hasDocument", {f"{{{NS_RDF}}}resource": from_doc})
        f_id_wrap = ET.SubElement(f_el, f"{{{NS_LS}}}hasIdentifier")
        f_sid = ET.SubElement(f_id_wrap, f"{{{NS_LS}}}StringBasedIdentifier")
        ET.SubElement(f_sid, f"{{{NS_LS}}}identifier").text = from_id

        t_wrap = ET.SubElement(link, f"{{{NS_LS}}}hasToLinkElement")
        t_el = ET.SubElement(t_wrap, f"{{{NS_LS}}}LinkElement", {f"{{{NS_RDF}}}about": f"{base}link/{link_idx}/to"})
        ET.SubElement(t_el, f"{{{NS_LS}}}hasDocument", {f"{{{NS_RDF}}}resource": to_doc})
        t_id_wrap = ET.SubElement(t_el, f"{{{NS_LS}}}hasIdentifier")
        t_sid = ET.SubElement(t_id_wrap, f"{{{NS_LS}}}StringBasedIdentifier")
        ET.SubElement(t_sid, f"{{{NS_LS}}}identifier").text = to_id

    for ent in registry.get("entities") or []:
        ekey = str(ent.get("key") or "")
        for lk in ent.get("links") or []:
            if lk.get("to"):
                _add_directed_link(
                    base + "container",
                    ekey,
                    base + "container",
                    str(lk["to"]),
                    str(lk.get("rel") or "related"),
                )
            if lk.get("card_id") and lk["card_id"] in doc_ids:
                _add_directed_link(
                    base + "container",
                    ekey,
                    doc_ids[lk["card_id"]],
                    str(lk.get("subject_ref") or lk.get("filename") or ekey),
                    f"tier:{lk.get('tier', 'linked')}",
                )
        if ent.get("type") == "space":
            gid = _approved_claims(ent).get("space.global_id", {}).get("value")
            num = _approved_claims(ent).get("space.number", {}).get("value")
            if gid and num:
                gids = gid if isinstance(gid, list) else [gid]
                for g in gids:
                    if g:
                        _add_directed_link(base + "container", ekey, base + "container", f"ifc_guid:{g}", f"space:{num}")

    return _indent_xml(idx_root), _indent_xml(ls_root)


def export_project(
    project: Any,
    *,
    fmt: str,
    out_path: str | Path,
) -> dict[str, Any]:
    """Export `_orchestrator/registry.json` as ISO 21597 `.icdd` archive or BOT/ICDD JSON-LD."""
    ws = project if isinstance(project, Workspace) else Workspace.open(project)
    registry = load_registry(ws)
    if registry is None:
        raise ValueError("No registry found: run 'haparchida-aec-orchestrator sync <project>' first.")

    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    if fmt == "jsonld":
        doc = build_jsonld(registry)
        dest.write_text(json.dumps(doc, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
        return {
            "format": "jsonld",
            "out": str(dest),
            "node_count": len(doc["@graph"]),
            "workspace": registry.get("workspace"),
        }

    if fmt == "icdd":
        index_xml, links_xml = _build_icdd_xml(registry)
        # Fixed DOS timestamp for byte-identical deterministic ICDD zip output
        fixed_dt = (2026, 1, 1, 0, 0, 0)
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for arcname, content in (("index.rdf", index_xml), ("Payload triples/links.rdf", links_xml)):
                zi = zipfile.ZipInfo(arcname, date_time=fixed_dt)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(zi, content.encode("utf-8"))
        return {
            "format": "icdd",
            "out": str(dest),
            "members": ["index.rdf", "Payload triples/links.rdf"],
            "workspace": registry.get("workspace"),
        }

    raise ValueError(f"Unsupported export format {fmt!r}: expected 'icdd' or 'jsonld'")
