# SPDX-License-Identifier: Apache-2.0
"""Deterministic builder for the European Golden Benchmark workspace (`GLD01_EU`).

Creates a complete synthetic multi-building AEC workspace with CDE spine, federated
IFC architecture & MEP manifests, multilingual vector-PDF drawings, BCF issues,
IDS/SHACL validation reports, and ground-truth `truth.json`. Standard library only.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

# The spec ships inside the package (package data), so an installed wheel can run the benchmark.
# benchmarks/golden/spec_v1.json in the repository is a copy for readers; tests keep both identical.
SPEC_PATH = Path(__file__).resolve().parent / "spec_v1.json"


def _sha(tag: str) -> str:
    return hashlib.sha256(f"haparchida-golden-gld01:{tag}".encode("utf-8")).hexdigest()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


def load_spec() -> dict[str, Any]:
    """The benchmark spec. A missing or broken spec is an error, never an empty benchmark."""
    if not SPEC_PATH.is_file():
        raise ValueError(
            f"benchmark spec not found: {SPEC_PATH.name} is missing from the aec_orchestrator.bench package; "
            "reinstall haparchida-aec-orchestrator"
        )
    try:
        spec = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"benchmark spec {SPEC_PATH.name} could not be read: {exc}") from exc
    if not isinstance(spec, dict) or not spec.get("expected_links"):
        raise ValueError(f"benchmark spec {SPEC_PATH.name} has no expected_links")
    return spec


def build_golden_workspace(root: str | Path) -> dict[str, Any]:
    """Populate `root` with the deterministic `GLD01_EU` workspace and return `truth`."""
    ws_root = Path(root)
    ws_root.mkdir(parents=True, exist_ok=True)
    spec = load_spec()
    ts = str(spec.get("fixed_generated_at") or "2026-11-18T12:00:00Z")

    # 1. Project profile
    profile = spec.get("project_profile") or {
        "schema": "haparchida.project_profile/1",
        "phase_template": "iso19650_gates",
        "national_annex": "de_din_spec_91391",
        "storey_numbering_convention": "european",
        "ground_level_code": "00",
        "vertical_datum": "dhhn2016",
        "area_standard": "din_277",
    }
    _write_json(ws_root / "_orchestrator" / "project_profile.json", profile)

    sha_arc_ifc = _sha("GLD01-ARC-B1-ZZ-M3-A-0001_C01.ifc")
    sha_mep_ifc = _sha("GLD01-MEP-B1-ZZ-M3-T-0001_C01.ifc")
    sha_drw_b1 = _sha("GLD01-ARC-B1-01-DR-A-0101_C02.pdf")
    sha_drw_b2_expected = _sha("GLD01-ARC-B2-00-DR-A-0201_P01.pdf:cde_hash")
    sha_drw_b2_actual = _sha("GLD01-ARC-B2-00-DR-A-0201_P01.pdf:changed_hash")  # E6: changed_content!

    # 2. CDE spine (`cde_out/gld01.cde.json`) with 4 containers + 1 BCF issue
    cde_doc = {
        "schema": "cde.project/1",
        "project_id": "GLD01",
        "project_name": "European Campus Golden Benchmark",
        "lifecycle_framework": "ISO_19650",
        "generated_at": ts,
        "anonymized": True,
        "containers": [
            {
                "container_id": "GLD01-ARC-B1-01-DR-A-0101",
                "title": "Building B1 First Floor Plan (1. OG / R+1)",
                "discipline": "architecture",
                "document_type": "drawing",
                "level": "01",
                "current_phase": "Construction",
                "current_status": "Published",
                "current_suitability": "A1",
                "current_revision": "C02",
                "revisions": [
                    {
                        "revision_id": "C02",
                        "filename": "GLD01-ARC-B1-01-DR-A-0101_C02.pdf",
                        "sha256": sha_drw_b1,
                        "status": "Published",
                        "suitability": "A1",
                        "phase": "Construction",
                        "uploaded_at": "2026-11-15T09:00:00Z",
                        "approved_at": "2026-11-17T16:30:00Z",
                        "organization": "ARC",
                        "contractual_role": "lead_appointed_party",
                        "approved_by": "ORG_AP_01",
                    }
                ],
            },
            {
                "container_id": "GLD01-ARC-B1-ZZ-M3-A-0001",
                "title": "Building B1 Architecture Federated Model",
                "discipline": "architecture",
                "document_type": "model",
                "level": "ZZ",
                "current_phase": "Construction",
                "current_status": "Published",
                "current_suitability": "A1",
                "current_revision": "C01",
                "revisions": [
                    {
                        "revision_id": "C01",
                        "filename": "GLD01-ARC-B1-ZZ-M3-A-0001_C01.ifc",
                        "sha256": sha_arc_ifc,
                        "status": "Published",
                        "suitability": "A1",
                        "phase": "Construction",
                        "uploaded_at": "2026-11-14T10:00:00Z",
                        "organization": "ARC",
                        "contractual_role": "lead_appointed_party",
                    }
                ],
            },
            {
                "container_id": "GLD01-MEP-B1-ZZ-M3-T-0001",
                "title": "Building B1 MEP Coordination Model",
                "discipline": "mep",
                "document_type": "model",
                "level": "ZZ",
                "current_phase": "Design",
                "current_status": "Shared",
                "current_suitability": "S3",
                "current_revision": "C01",
                "revisions": [
                    {
                        "revision_id": "C01",
                        "filename": "GLD01-MEP-B1-ZZ-M3-T-0001_C01.ifc",
                        "sha256": sha_mep_ifc,
                        "status": "Shared",
                        "suitability": "S3",
                        "phase": "Design",
                        "uploaded_at": "2026-11-15T11:00:00Z",
                        "organization": "MEP",
                        "contractual_role": "task_team",
                    }
                ],
            },
            {
                "container_id": "GLD01-ARC-B2-00-DR-A-0201",
                "title": "Building B2 Ground Floor Plan (Begane Grond / RDC)",
                "discipline": "architecture",
                "document_type": "drawing",
                "level": "00",
                "current_phase": "Design",
                "current_status": "Shared",
                "current_suitability": "S2",
                "current_revision": "P01",
                "revisions": [
                    {
                        "revision_id": "P01",
                        "filename": "GLD01-ARC-B2-00-DR-A-0201_P01.pdf",
                        "sha256": sha_drw_b2_expected,
                        "status": "Shared",
                        "suitability": "S2",
                        "phase": "Design",
                        "uploaded_at": "2026-11-16T08:00:00Z",
                        "organization": "ARC",
                        "contractual_role": "task_team",
                    }
                ],
            },
        ],
        "bcf_issues": [
            {
                "topic_guid": "bcf-gld01-fire-001",
                "title": "Fire door rating missing on Room 1.04",
                "status": "Open",
                "priority": "High",
                "assigned_to": "USER_ARC_01",
                "linked_container_ids": ["GLD01-ARC-B1-01-DR-A-0101", "GLD01-ARC-B1-ZZ-M3-A-0001"],
            }
        ],
    }
    _write_json(ws_root / "cde_out" / "gld01.cde.json", cde_doc)

    # 3. IFC Architecture model (`ifc_out/arch/`) — EPSG:25832, Eastings 445000.0
    #    Storey 02 deliberately named "EG" at +6.40m to trigger E4 (storey_level)
    #    Space 1.04 = 21.20 m2 (E3 conflict vs drawing 24.50 m2); Space 1.09 on level 02 (E5 cross-storey)
    arch_manifest = {
        "format": "haparchida-ifc-manifest",
        "format_version": "0.2.0",
        "source": {
            "filename": "GLD01-ARC-B1-ZZ-M3-A-0001_C01.ifc",
            "size_bytes": 120000,
            "sha256": sha_arc_ifc,
            "schema": "IFC4",
            "originating_system": "ArchiCAD 28",
            "time_stamp": ts,
        },
        "units": {"length_to_meter_scale": 1.0, "area_to_m2_scale": 1.0},
        "georeferencing": {
            "projected_crs": [{"Name": "EPSG:25832", "VerticalDatum": "DHHN2016"}],
            "map_conversions": [{"Eastings": 445000.0, "Northings": 5810000.0, "OrthogonalHeight": 35.0}],
        },
        "spatial_tree": [
            {
                "ifc_class": "IfcProject",
                "global_id": "0ProjArch000000000001",
                "name": "GLD01",
                "children": [
                    {
                        "ifc_class": "IfcBuilding",
                        "global_id": "0BldgB100000000000001",
                        "name": "B1",
                        "children": [
                            {
                                "ifc_class": "IfcBuildingStorey",
                                "global_id": "0St00Arch000000000001",
                                "name": "00 Erdgeschoss",
                                "elevation_m": 0.0,
                                "children": [],
                            },
                            {
                                "ifc_class": "IfcBuildingStorey",
                                "global_id": "0St01Arch000000000002",
                                "name": "01 Obergeschoss",
                                "elevation_m": 3.2,
                                "children": [
                                    {"ifc_class": "IfcSpace", "global_id": "0Sp104000000000000001", "name": "1.04", "attributes": {"LongName": "Office North"}},
                                ],
                            },
                            {
                                "ifc_class": "IfcBuildingStorey",
                                "global_id": "0St02Arch000000000003",
                                "name": "02 Obergeschoss",
                                "elevation_m": 6.4,
                                "children": [
                                    {"ifc_class": "IfcSpace", "global_id": "0Sp109000000000000002", "name": "1.09", "attributes": {"LongName": "Meeting Room"}},
                                ],
                            },
                            {
                                "ifc_class": "IfcBuildingStorey",
                                "global_id": "0St03Arch000000000004",
                                "name": "EG",  # E4: name says ground (00) while elevation (+9.60) is upper floor!
                                "elevation_m": 9.6,
                                "children": [],
                            },
                        ],
                    }
                ],
            }
        ],
    }
    arch_compact = {
        "format": "haparchida-ifc-compact-json",
        "format_version": "0.2.0",
        "schema": "IFC4",
        "source_file": "GLD01-ARC-B1-ZZ-M3-A-0001_C01.ifc",
        "elements": [
            {
                "global_id": "0Sp104000000000000001",
                "ifc_class": "IfcSpace",
                "attributes": {"LongName": "Office North"},
                "quantities": {"Qto_SpaceBaseQuantities": {"NetFloorArea": {"value": 21.20, "si_value": 21.20, "si_unit": "m2"}}},
                "properties": {},
            },
            {
                "global_id": "0Sp109000000000000002",
                "ifc_class": "IfcSpace",
                "attributes": {"LongName": "Meeting Room"},
                "quantities": {"Qto_SpaceBaseQuantities": {"NetFloorArea": {"value": 18.50, "si_value": 18.50, "si_unit": "m2"}}},
                "properties": {},
            },
        ],
    }
    _write_json(ws_root / "ifc_out" / "arch" / "00_manifest.json", arch_manifest)
    _write_json(ws_root / "ifc_out" / "arch" / "GLD01-ARC-B1-ZZ-M3-A-0001_C01.compact.json", arch_compact)

    # 4. IFC MEP model (`ifc_out/mep/`) — E7 CRS mismatch (EPSG:31467) & E8 Eastings offset (+12.5 m)
    mep_manifest = {
        "format": "haparchida-ifc-manifest",
        "format_version": "0.2.0",
        "source": {
            "filename": "GLD01-MEP-B1-ZZ-M3-T-0001_C01.ifc",
            "size_bytes": 95000,
            "sha256": sha_mep_ifc,
            "schema": "IFC4",
            "originating_system": "Revit 2025",
            "time_stamp": ts,
        },
        "units": {"length_to_meter_scale": 1.0, "area_to_m2_scale": 1.0},
        "georeferencing": {
            "projected_crs": [{"Name": "EPSG:31467", "VerticalDatum": "DHHN2016"}],  # E7
            "map_conversions": [{"Eastings": 445012.5, "Northings": 5810000.0, "OrthogonalHeight": 35.0}],  # E8
        },
        "spatial_tree": [
            {
                "ifc_class": "IfcProject",
                "global_id": "0ProjMep0000000000001",
                "name": "GLD01",
                "children": [
                    {
                        "ifc_class": "IfcBuilding",
                        "global_id": "0BldgB1Mep00000000001",
                        "name": "B1",
                        "children": [
                            {"ifc_class": "IfcBuildingStorey", "global_id": "0St01Mep0000000000001", "name": "01 Obergeschoss", "elevation_m": 3.2, "children": []},
                        ],
                    }
                ],
            }
        ],
    }
    _write_json(ws_root / "ifc_out" / "mep" / "00_manifest.json", mep_manifest)

    # 5. Vector PDF drawings (`vectorpdf_out/`)
    #    Drawing B1: same filename as CDE C02 but different sha256 (E6), title block says C01 (E1) + Shared (E2)
    #    Wait: if title block says C01 while CDE current_revision is C02, registry treats it as older revision C01 unless revision matches;
    #    to test BOTH E1 (revision conflict) and E2 (status conflict) cleanly on current container, let's put E1/E2 on B2 drawing or keep B1 as current revision!
    #    Let's check: in registry.py line 298:
    #    `if current and rev and rev != str(current).upper():` -> routes to older revision!
    #    Whereas if CDE has current_revision C02 AND drawing B1 has filename C02 (so tier=T2 filename matches revision C02),
    #    then `rev` from link is `C02` == `current` -> goes to container:GLD01-ARC-B1-01-DR-A-0101, where drawing claim `revision=C01` conflicts with CDE `revision=C02` (E1)
    #    AND drawing claim `status=shared` conflicts with CDE `status=published` (E2)!
    #    YES!! Look at registry.py line 293: `rev = lk.get("revision") or ...` -> `lk["revision"]` is `"C02"` (from T2 filename match)!
    #    So E1, E2, E3, E5, E6 ALL fire cleanly on B1!
    drw_b1 = {
        "schema": "vectorpdf.drawing/1",
        "doc_id": sha_drw_b1[:12],
        "sha256": sha_drw_b1,
        "ingested_at": ts,
        "source_filename": "GLD01-ARC-B1-01-DR-A-0101_C02.pdf",
        "logical_plan_candidate": "GLD01-ARC-B1-01-DR-A-0101",
        "pages": [
            {
                "title_block": {
                    "fields": {
                        "plan_id": "GLD01-ARC-B1-01-DR-A-0101",
                        "revision": "C01",  # E1: conflicts with CDE C02
                        "status": "Shared S3",  # E2: conflicts with CDE Published
                        "issue_date": "2026-11-16",
                        "scales": ["1:100"],
                    },
                    "raw_lines": ["1. OG", "OKFF +3.20"],
                },
                "entities": {
                    "rooms": [
                        {"room_id": "1.04", "name": "Office North", "area_m2": "24.50", "area_value_m2": 24.50, "raw_line": "1.04 Office North NRF 24.50 m2"},  # E3: 24.50 vs IFC 21.20
                        {"room_id": "1.09", "name": "Meeting Room", "area_m2": "18.50", "area_value_m2": 18.50, "raw_line": "1.09 Meeting Room NRF 18.50 m2"},  # E5: on level 01 vs IFC level 02
                    ],
                    "elevations": ["OKFF +3.20"],
                },
            }
        ],
    }
    drw_b2 = {
        "schema": "vectorpdf.drawing/1",
        "doc_id": sha_drw_b2_actual[:12],
        "sha256": sha_drw_b2_actual,
        "ingested_at": ts,
        "source_filename": "GLD01-ARC-B2-00-DR-A-0201_P01.pdf",
        "logical_plan_candidate": "GLD01-ARC-B2-00-DR-A-0201",
        "pages": [
            {
                "title_block": {
                    "fields": {
                        "plan_id": "GLD01-ARC-B2-00-DR-A-0201",
                        "revision": "P01",
                        "status": "Gedeeld S2",
                        "issue_date": "2026-11-16",
                        "scales": ["1:100"],
                    },
                    "raw_lines": ["Begane Grond", "OKFF +0.00"],
                },
                "entities": {
                    "rooms": [
                        {"room_id": "0.01", "name": "Entree", "area_m2": "32.00", "area_value_m2": 32.00, "raw_line": "0.01 Entree GBO 32.00 m2"},
                    ],
                    "elevations": ["OKFF +0.00"],
                },
            }
        ],
    }
    _write_json(ws_root / "vectorpdf_out" / "GLD01-ARC-B1-01-DR-A-0101_C02.json", drw_b1)
    _write_json(ws_root / "vectorpdf_out" / "GLD01-ARC-B2-00-DR-A-0201_P01.json", drw_b2)

    # 6. Validation reports (`validation_out/`) — E9 IDS failure + E10 SHACL failure
    ids_report = {
        "standard": "ids",
        "container_id": "GLD01-ARC-B1-ZZ-M3-A-0001",
        "specifications": [
            {"id": "IDS-SPACE-NAME-01", "name": "All spaces have names", "status": True},
            {"id": "IDS-FIRE-01", "name": "Fire doors require FireRating property", "status": False},  # E9
        ],
    }
    shacl_report = {
        "@type": "sh:ValidationReport",
        "container_id": "GLD01-ARC-B1-ZZ-M3-A-0001",
        "sh:conforms": False,
        "@graph": [
            {
                "@type": "sh:ValidationResult",
                "sh:sourceShape": "sh:SpaceAreaShape",  # E10
                "sh:resultSeverity": "sh:Violation",
                "sh:resultMessage": "NetFloorArea mismatch exceeds tolerance",
            }
        ],
    }
    _write_json(ws_root / "validation_out" / "gld01_fire.ids.json", ids_report)
    _write_json(ws_root / "validation_out" / "gld01_spaces.shacl.jsonld", shacl_report)

    truth = {
        "benchmark_id": spec.get("benchmark_id", "GLD01_EU"),
        "fixed_generated_at": ts,
        "expected_links": spec.get("expected_links", []),
        "injected_errors": spec.get("injected_errors", []),
        "thresholds": spec.get("thresholds", {}),
    }
    _write_json(ws_root / "truth.json", truth)
    return truth
