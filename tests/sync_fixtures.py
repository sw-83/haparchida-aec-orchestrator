# SPDX-License-Identifier: Apache-2.0
"""A synthetic project for `sync`: native outputs of every converter, with injected errors.

| Error | Where | Expected |
|---|---|---|
| E1 status | register "Published A1", title block of rev C "Shared S3" | status and suitability conflicts |
| E3 area | room 1.04: drawing 21.20 m², IFC NetFloorArea 24.10 m² | space.area_m2 conflict |
| E4 renamed | `Copy of plan.pdf` has the sha256 of rev C | recognized as the same source (duplicate card) |
| E9 name | "Meeting" on the drawing, "Besprechung" in IFC | space.name unresolved, no question |
| older revision | rev B drawing with room 1.04 at 18.40 m² | goes to revision B, room left out |
| ambiguous | `shared_sheet.pdf` is in two containers | ambiguous_match question |
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from aec_orchestrator.agent_tools import load_default_settings

GR = "PRJ01-ARC-B1-01-GR-0101"
DT = "PRJ01-ARC-B1-01-DT-0404"
M3 = "PRJ01-ARC-B1-XX-M3-A-0001"
RP = "PRJ01-FIR-B1-XX-RP-F-0001"
AM1 = "PRJ01-ARC-B1-02-GR-0201"
AM2 = "PRJ01-ARC-B1-03-GR-0301"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


SHA = {k: sha(k) for k in ("gr_b", "gr_c", "dt_a", "dt_a_new", "ifc", "rp", "amb")}


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data, indent=1), encoding="utf-8")


def _rev(rev, status, suit, filename, sha256, **extra):
    return {"revision_id": rev, "status": status, "raw_status": status, "suitability": suit, "phase": "LP5",
            "filename": filename, "sha256": sha256, "uploaded_at": "2026-11-18T09:00:00Z", **extra}


def _container(cid, rev, status, suit, level, doc_type, revisions, title=""):
    return {"container_id": cid, "current_revision": rev, "current_status": status, "current_suitability": suit,
            "current_phase": "LP5", "discipline": "ARC" if "-ARC-" in cid else "FIR", "document_type": doc_type,
            "level": level, "title": title, "revisions": revisions}


def _drawing(name, plan, rev, status, sha256, rooms=(), issue="2026-11-18"):
    return {
        "schema": "vectorpdf.drawing/1",
        "doc_id": sha256[:12],
        "sha256": sha256,
        "ingested_at": "2026-12-01T10:00:00+00:00",
        "source_filename": name,
        "logical_plan_candidate": plan,
        "observed_metadata": {"filename_candidates": {"revision_candidates": [rev] if rev else []}},
        "quality_audit": {"audit_status": "verified", "warnings": []},
        "pages": [{
            "plankopf": {"fields": {"plan_id": plan, "revision": rev, "status": status, "issue_date": issue,
                                    "scales": ["1:100"]}},
            "entities": {"rooms": [{"room_id": n, "name": nm, "area_m2": a, "raw_line": f"Room {n} {nm} NRF {a} m2"}
                                   for n, nm, a in rooms]},
        }] if plan or rooms else [{"plankopf": {"fields": {}}}],
    }


def make_sync_workspace(root: Path, *, storey_names=("Erdgeschoss", "1. Obergeschoss")) -> Path:
    _write(root / "_orchestrator" / "agent_settings.json", load_default_settings())

    cde = {
        "schema": "cde.project/1",
        "project_id": "PRJ01",
        "generated_at": "2026-12-01T12:00:00Z",
        "containers": [
            _container(GR, "C", "Published", "A1", "01", "Drawing", [
                _rev("B", "Shared", "S3", f"{GR}_RevB.pdf", SHA["gr_b"]),
                _rev("C", "Published", "A1", f"{GR}_RevC.pdf", SHA["gr_c"]),
            ], title="Floor plan level 01"),
            _container(DT, "A", "WIP", "S0", "", "Drawing", [_rev("A", "WIP", "S0", f"{DT}_RevA.pdf", SHA["dt_a"])]),
            _container(M3, "C01", "Published", "A1", "XX", "Model", [_rev("C01", "Published", "A1", f"{M3}_C01.ifc", SHA["ifc"])]),
            _container(RP, "C01", "Published", "A1", "XX", "Report", [_rev("C01", "Published", "A1", f"{RP}_C01.pdf", SHA["rp"])],
                       title="Fire Safety Concept"),
            _container(AM1, "A", "WIP", "S0", "02", "Drawing", [_rev("A", "WIP", "S0", "shared_sheet.pdf", "")]),
            _container(AM2, "A", "WIP", "S0", "03", "Drawing", [_rev("A", "WIP", "S0", "shared_sheet.pdf", "")]),
        ],
    }
    _write(root / "cde_out" / "prj01.cde.json", cde)

    vp = root / "vectorpdf_out"
    _write(vp / "GR_RevC.json", _drawing(f"{GR}_RevC.pdf", GR, "C", "Shared S3", SHA["gr_c"], [("1.04", "Meeting", "21.20")]))
    _write(vp / "GR_RevB.json", _drawing(f"{GR}_RevB.pdf", GR, "B", "Shared S3", SHA["gr_b"], [("1.04", "Meeting", "18.40")]))
    _write(vp / "Copy_of_plan.json", _drawing("Copy of plan.pdf", "", "", "", SHA["gr_c"]))
    _write(vp / "DT_RevA.json", _drawing(f"{DT}_RevA.pdf", DT, "A", "WIP S0", SHA["dt_a_new"]))
    _write(vp / "shared_sheet.json", _drawing("shared_sheet.pdf", "", "", "", SHA["amb"]))

    ifc = root / "ifc_out"
    _write(ifc / "00_manifest.json", {
        "format": "haparchida-ifc-manifest",
        "source": {"filename": f"{M3}_C01.ifc", "sha256": SHA["ifc"], "schema": "IFC4", "size_bytes": 1000,
                   "authoring_applications": ["Synthetic CAD 1.0"], "time_stamp": "2026-11-30T10:00:00+01:00"},
        "units": {"declared_units": [{"unittype": "AREAUNIT", "name": "SQUARE_METRE"}]},
        "spatial_tree": [{"ifc_class": "IfcProject", "global_id": "P0", "children": [
            {"ifc_class": "IfcBuilding", "global_id": "B0", "children": [
                {"ifc_class": "IfcBuildingStorey", "global_id": "S00", "name": storey_names[0], "elevation_m": 0.0, "children": []},
                {"ifc_class": "IfcBuildingStorey", "global_id": "S01", "name": storey_names[1], "elevation_m": 3.2, "children": [
                    {"ifc_class": "IfcSpace", "global_id": "SP104", "name": "1.04", "attributes": {"LongName": "Besprechung"}},
                ]},
            ]},
        ]}],
    })
    _write(ifc / "model.compact.json", {
        "format": "haparchida-ifc-compact", "source_file": f"{M3}_C01.ifc",
        "elements": [{"global_id": "SP104", "ifc_class": "IfcSpace", "attributes": {"LongName": "Besprechung"},
                      "quantities": {"Qto_SpaceBaseQuantities": {"NetFloorArea": 24.1}}}],
    })

    slug = f"{RP}_C01"
    _write(root / "pdf_markdown_out" / "_library" / "catalog.jsonl",
           json.dumps({"slug": slug, "record": f"{slug}/{slug}.json", "sha256": SHA["rp"]}) + "\n")
    _write(root / "pdf_markdown_out" / slug / f"{slug}.json", {
        "schema": "pdf_markdown.document/1", "slug": slug, "title": "Fire Safety Concept PRJ01", "updated": "2026-12-01",
        "source": {"file": f"{slug}.pdf", "sha256": SHA["rp"]}, "pages": [],
    })

    _write(root / "raw" / "mail" / "linked.md",
           '---\nsubject: "Fire safety concept"\ndate: "2026-03-01"\n'
           f'attachments: ["{RP}_C01.pdf (120 KB)"]\n---\n\nbody\n')
    _write(root / "raw" / "mail" / "other.md", '---\nsubject: "Lunch"\ndate: "2026-03-02"\n---\n\nbody\n')
    return root


class SyncWorkspace:
    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs

    def __enter__(self) -> Path:
        self._tmp = Path(tempfile.mkdtemp(prefix="hap_sync_")).resolve()
        return make_sync_workspace(self._tmp / "PRJ01", **self.kwargs)

    def __exit__(self, *exc) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)
