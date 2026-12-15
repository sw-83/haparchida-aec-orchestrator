# SPDX-License-Identifier: Apache-2.0
"""Example cards for the tests. The IFC card uses real values from the public
KIT AC20-FZK-Haus model as converted by haparchida-ifc-json; the other two are
synthetic, matching the converter fixtures."""

from __future__ import annotations

import copy
import hashlib

from aec_orchestrator.contract import card_check

GENERATED_AT = "2026-12-06T12:00:00Z"
SHA_FZK = "ea6f04eaf92fac4d7ad0038bc3d2dfea4c094dd3f516ecc33c50bf1835ca108d"
SHA_PLAN = hashlib.sha256(b"synthetic PRJ01-ARC-B1-01-GR-0101_RevC.pdf").hexdigest()
SHA_REG_A = hashlib.sha256(b"synthetic thinkproject register").hexdigest()
SHA_REG_B = hashlib.sha256(b"synthetic dalux register").hexdigest()
SHA_ARC_C01 = hashlib.sha256(b"synthetic PRJ01-ARC-B1-01-DR-A-0101_C01.pdf").hexdigest()


def cl(key, value, raw, method, evidence, confidence="high", origin="observed", unit=None, qualifiers=None):
    claim = {"key": key, "value": value, "raw": raw, "origin": origin, "method": method,
             "evidence": evidence, "confidence": confidence}
    if unit is not None:
        claim["unit"] = unit
    if qualifiers:
        claim["qualifiers"] = qualifiers
    return claim


def _base(tool, schema, source, outputs):
    return {"schema": "haparchida.card/1", "card_id": "", "producer": {"tool": tool, "version": "0.2.0", "schema": schema,
            "generated_at": GENERATED_AT}, "source": source, "outputs": outputs, "context": None,
            "subjects": [], "relations": [], "warnings": []}


def ifc_card() -> dict:
    card = _base("haparchida-ifc-json", "ifc.manifest/1",
                 {"kind": "file", "doc_id": "", "sha256": SHA_FZK, "filename": "AC20-FZK-Haus.ifc", "size_bytes": 2526544,
                  "media_type": "application/x-step", "inputs": []},
                 [{"role": "manifest", "path": "00_manifest.json", "schema": "ifc.manifest/1"},
                  {"role": "compact", "path": "AC20-FZK-Haus.compact.json", "schema": "ifc.compact/1"}])
    eg, dg = "storey:2eyxpyOx95m90jmsXLOuR0", "storey:273g3wqLzDtfYIl7qqkgcO"
    card["subjects"] = [
        {"ref": "model", "type": "container", "claims": [
            cl("container_id", "AC20-FZK-HAUS", "AC20-FZK-Haus", "filename.stem", "manifest:/source/filename", "low"),
            cl("iso19650.conformance", "non_conforming", "AC20-FZK-Haus", "iso19650.parse_7_field", "manifest:/source/filename", origin="derived"),
            cl("document_type", "model", "IFC4", "media_type.ifc", "manifest:/source/schema", origin="derived"),
            cl("model.ifc_schema", "IFC4", "IFC4", "ifc.header.FILE_SCHEMA", "manifest:/source/schema", "exact"),
            cl("model.authored_at", "2016-12-21T17:54:06", "2016-12-21T17:54:06", "ifc.header.FILE_NAME.time_stamp",
               "manifest:/source/time_stamp", qualifiers={"tz": "unknown"}),
        ]},
        {"ref": eg, "type": "storey", "claims": [
            cl("storey.global_id", "2eyxpyOx95m90jmsXLOuR0", "2eyxpyOx95m90jmsXLOuR0", "ifc.GlobalId",
               "manifest:/spatial_tree/0/children/0/children/0/children/0/global_id", "exact"),
            cl("storey.name", "Erdgeschoss", "Erdgeschoss", "ifc.IfcBuildingStorey.Name",
               "manifest:/spatial_tree/0/children/0/children/0/children/0/name", "exact"),
            cl("storey.elevation_m", 0.0, 0.0, "ifc.Elevation*length_to_meter_scale",
               "manifest:/spatial_tree/0/children/0/children/0/children/0/elevation_m", "exact", unit="m"),
            cl("level_code", "00", "Erdgeschoss", "vocab:level_label", "manifest:/spatial_tree/0/children/0/children/0/children/0/name",
               origin="derived"),
        ]},
        {"ref": dg, "type": "storey", "claims": [
            cl("storey.name", "Dachgeschoss", "Dachgeschoss", "ifc.IfcBuildingStorey.Name",
               "manifest:/spatial_tree/0/children/0/children/0/children/1/name", "exact"),
            cl("storey.elevation_m", 2.7, 2.7, "ifc.Elevation*length_to_meter_scale",
               "manifest:/spatial_tree/0/children/0/children/0/children/1/elevation_m", "exact", unit="m"),
            cl("level_code", None, "Dachgeschoss", "vocab:level_label", "manifest:/spatial_tree/0/children/0/children/0/children/1/name",
               "low", origin="derived"),
        ]},
        {"ref": "space:0Lt8gR_E9ESeGH5uY_g9e9", "type": "space", "claims": [
            cl("space.number", "5", "5", "ifc.IfcSpace.Name", "compact:/elements/0/name"),
            cl("space.name", "Wohnen", "Wohnen", "ifc.IfcSpace.LongName", "compact:/elements/0/attributes/LongName"),
        ]},
        {"ref": "space:2dQFggKBb1fOc1CqZDIDlx", "type": "space", "claims": [
            cl("space.number", "7", "7", "ifc.IfcSpace.Name", "compact:/elements/1/name"),
            cl("space.name", "Galerie", "Galerie", "ifc.IfcSpace.LongName", "compact:/elements/1/attributes/LongName"),
        ]},
    ]
    card["relations"] = [
        {"from": eg, "rel": "part_of", "to": "model"},
        {"from": dg, "rel": "part_of", "to": "model"},
        {"from": "space:0Lt8gR_E9ESeGH5uY_g9e9", "rel": "in_storey", "to": eg},
        {"from": "space:2dQFggKBb1fOc1CqZDIDlx", "rel": "in_storey", "to": dg},
    ]
    return card_check.finalize_card(card)


def vectorpdf_card() -> dict:
    card = _base("haparchida-vectorpdf-json", "vectorpdf.drawing/1",
                 {"kind": "file", "doc_id": "", "sha256": SHA_PLAN, "filename": "PRJ01-ARC-B1-01-GR-0101_RevC.pdf",
                  "size_bytes": 4096, "media_type": "application/pdf", "inputs": []},
                 [{"role": "native", "path": "PRJ01-ARC-B1-01-GR-0101_RevC.json", "schema": "vectorpdf.drawing/1"}])
    tb = "native:/pages/0/title_block/fields"
    card["subjects"] = [
        {"ref": "doc", "type": "container", "claims": [
            cl("container_id", "PRJ01-ARC-B1-01-GR-0101", "PRJ01-ARC-B1-01-GR-0101", "regex:title_block.plan_id", f"{tb}/plan_id"),
            cl("revision", "C", "C", "regex:title_block.revision", f"{tb}/revision"),
            cl("status", "shared", "Shared S3", "vocab:status", f"{tb}/status"),
            cl("suitability", "S3", "Shared S3", "regex:suitability", f"{tb}/status"),
            cl("scale_denominators", [100], ["1:100"], "regex:scale", f"{tb}/scales", unit="ratio"),
            cl("issue_date", "2026-11-18", "2026-11-18", "regex:date", f"{tb}/issue_date"),
            cl("drawing_type", "floor_plan", "Floor Plan / General Arrangement", "vocab:drawing_type", f"{tb}/plan_type"),
            cl("finished_floor_elevation_m", 3.2, "OKFF +3.20", "regex:elevation.ffl", "native:/pages/0/entities/elevations/0", unit="m"),
        ]},
        {"ref": "room:1.04", "type": "space", "claims": [
            cl("space.number", "1.04", "Room 1.04 Meeting NRF 21.20 m2 OKFF +3.20", "regex:room_stamp", "native:/pages/0/entities/rooms/0/room_id"),
            cl("space.name", "Meeting", "Meeting", "regex:room_stamp", "native:/pages/0/entities/rooms/0/name"),
            cl("space.area_m2", 21.2, "21.20", "regex:room_stamp.area", "native:/pages/0/entities/rooms/0/area_m2", unit="m2",
               qualifiers={"area_basis": "net_floor_area"}),
        ]},
    ]
    card["relations"] = [{"from": "room:1.04", "rel": "shown_on", "to": "doc"}]
    return card_check.finalize_card(card)


def cde_card() -> dict:
    bundle = card_check.bundle_sha256([SHA_REG_A, SHA_REG_B])
    card = _base("haparchida-cde-json", "cde.project/1",
                 {"kind": "bundle", "doc_id": "", "sha256": bundle, "filename": "prj01", "size_bytes": None, "media_type": None,
                  "inputs": [{"filename": "fixture_a_thinkproject_de.csv", "sha256": SHA_REG_A, "role": "register", "profile": "thinkproject_de"},
                             {"filename": "fixture_b_dalux_site.xlsx", "sha256": SHA_REG_B, "role": "register", "profile": "dalux_en"}]},
                 [{"role": "native", "path": "prj01.cde.json", "schema": "cde.project/1"}])
    cont = "container:PRJ01-ARC-B1-01-DR-A-0101"
    rev = "rev:PRJ01-ARC-B1-01-DR-A-0101@C01#cde_fixture_a_thinkproject_de"
    card["subjects"] = [
        {"ref": cont, "type": "container", "claims": [
            cl("container_id", "PRJ01-ARC-B1-01-DR-A-0101", "PRJ01-ARC-B1-01-DR-A-0101", "register.column", "native:/containers/0/container_id", "exact"),
            cl("iso19650.project", "PRJ01", "PRJ01-ARC-B1-01-DR-A-0101", "iso19650.parse_7_field", "native:/containers/0/container_id", origin="derived"),
            cl("discipline", "architecture", "Architektur", "vocab:discipline", "native:/containers/0/discipline"),
            cl("document_type", "drawing", "Grundriss", "vocab:document_type", "native:/containers/0/document_type"),
            cl("level_code", "01", "01.OG", "vocab:level_label", "native:/containers/0/level"),
        ]},
        {"ref": rev, "type": "revision", "claims": [
            cl("revision", "C01", "C01", "register.column", "native:/containers/0/revisions/2/revision_id", "exact"),
            cl("status", "published", "Freigegeben", "register.status_map", "native:/containers/0/revisions/2/status"),
            cl("artifact.sha256", SHA_ARC_C01, SHA_ARC_C01, "register.column", "native:/containers/0/revisions/2/sha256", "exact"),
            cl("artifact.filename", "PRJ01-ARC-B1-01-DR-A-0101_C01.pdf", "PRJ01-ARC-B1-01-DR-A-0101_C01.pdf", "register.column",
               "native:/containers/0/revisions/2/filename"),
            cl("uploaded_at", "2026-04-05T00:00:00Z", "05.04.2026", "normalize_timestamp", "native:/containers/0/revisions/2/uploaded_at",
               "medium", qualifiers={"tz": "assumed_utc"}),
        ]},
    ]
    card["relations"] = [{"from": rev, "rel": "revision_of", "to": cont}]
    return card_check.finalize_card(card)


def all_cards() -> dict[str, dict]:
    return {"ifc": ifc_card(), "vectorpdf": vectorpdf_card(), "cde": cde_card()}


def mutated(card: dict, fn) -> dict:
    out = copy.deepcopy(card)
    fn(out)
    return out
