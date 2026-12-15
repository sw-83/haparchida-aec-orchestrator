# SPDX-License-Identifier: Apache-2.0
"""Regression tests for haparchida-aec-orchestrator."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from aec_orchestrator.adapters import adapter_cards
from aec_orchestrator.contract import card_check
from aec_orchestrator.monitor import Workspace, build_snapshot
from aec_orchestrator.sync import run_sync

from sync_fixtures import GR, SHA, SyncWorkspace, _drawing, _rev, sha
from test_sync import decide, entity, links, registry

try:
    import jsonschema
except ImportError:
    jsonschema = None


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _put(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")


class WaveAHardeningTests(unittest.TestCase):
    def test_real_registry_validates_against_context_schema(self):
        with SyncWorkspace() as root:
            run_sync(root)
            reg = registry(root)
            errors = card_check.validate_context(reg)
            self.assertEqual(errors, [])
            if jsonschema is not None:
                ref = jsonschema.Draft202012Validator(card_check.context_schema())
                self.assertEqual(list(ref.iter_errors(reg)), [])

    def test_ifc_authoring_app_dict_and_non_m2_area_conversion(self):
        with SyncWorkspace() as root:
            mpath = root / "ifc_out" / "00_manifest.json"
            manifest = _json(mpath)
            manifest["source"]["authoring_applications"] = [{"name": "Archicad", "version": "28.0"}]
            manifest["units"] = {"declared_units": [{"unittype": "AREAUNIT", "name": "SQUARE_FOOT", "prefix": None}]}
            _put(mpath, manifest)

            cpath = root / "ifc_out" / "model.compact.json"
            compact = _json(cpath)
            compact["elements"][0] = {
                "global_id": "SP104",
                "ifc_class": "IfcSpace",
                "quantities": {"Qto_SpaceBaseQuantities": {"NetFloorArea": {"value": 100.0}}},
            }
            _put(cpath, compact)

            ifc_card = next(c for c, n in adapter_cards(Workspace.open(root)) if n.endswith("00_manifest.json"))
            doc = next(s for s in ifc_card["subjects"] if s["ref"] == "doc")
            app = next(c["value"] for c in doc["claims"] if c["key"] == "model.authoring_app")
            self.assertEqual(app, "Archicad 28.0")
            self.assertNotIn("{", app)

            space = next(s for s in ifc_card["subjects"] if s["ref"] == "space:SP104")
            area = next(c["value"] for c in space["claims"] if c["key"] == "space.area_m2")
            self.assertAlmostEqual(area, 9.2903, places=4)

    def test_mep_spaces_do_not_collide_with_architectural_rooms(self):
        with SyncWorkspace() as root:
            mpath = root / "ifc_out" / "00_manifest.json"
            manifest = _json(mpath)
            storey_children = manifest["spatial_tree"][0]["children"][0]["children"][1]["children"]
            storey_children.append({"ifc_class": "IfcSpace", "global_id": "SP104_MEP", "name": "1.04", "attributes": {"LongName": "Meeting MEP"}})
            _put(mpath, manifest)

            cpath = root / "ifc_out" / "model.compact.json"
            compact = _json(cpath)
            compact["elements"].append({
                "global_id": "SP104_MEP",
                "ifc_class": "IfcSpace",
                "properties": {"PSet_Revit_Mechanical - Flow": {"Airflow": 50.0}},
                "quantities": {"GSA Space Areas": {"GSA BIM Area": {"value": 15.0, "ifc_quantity_type": "IfcQuantityArea"}}},
            })
            _put(cpath, compact)

            run_sync(root)
            reg = registry(root)
            arch_ent = entity(reg, "space:01/1.04")
            mep_ent = entity(reg, "space:01/1.04@mep")
            self.assertIn("ifc:SP104", arch_ent["members"])
            self.assertNotIn("ifc:SP104_MEP", arch_ent["members"])
            self.assertEqual(mep_ent["members"], ["ifc:SP104_MEP"])

    def test_multibuilding_storeys_and_spaces_stay_isolated(self):
        with SyncWorkspace() as root:
            mpath = root / "ifc_out" / "00_manifest.json"
            manifest = _json(mpath)
            manifest["spatial_tree"] = [{
                "ifc_class": "IfcSite", "global_id": "SITE1", "name": "Campus",
                "children": [
                    {"ifc_class": "IfcBuilding", "global_id": "BLDG_A", "name": "BuildingA", "children": [
                        {"ifc_class": "IfcBuildingStorey", "global_id": "ST_A0", "name": "EG", "elevation_m": 0.0, "children": [
                            {"ifc_class": "IfcSpace", "global_id": "SP_A01", "name": "101", "attributes": {"LongName": "Lobby A"}},
                        ]},
                    ]},
                    {"ifc_class": "IfcBuilding", "global_id": "BLDG_B", "name": "BuildingB", "children": [
                        {"ifc_class": "IfcBuildingStorey", "global_id": "ST_B0", "name": "EG", "elevation_m": 0.0, "children": [
                            {"ifc_class": "IfcSpace", "global_id": "SP_B01", "name": "101", "attributes": {"LongName": "Lobby B"}},
                        ]},
                    ]},
                ],
            }]
            _put(mpath, manifest)
            run_sync(root)
            reg = registry(root)
            keys = {e["key"] for e in reg["entities"]}
            self.assertIn("storey:BuildingA/00", keys)
            self.assertIn("storey:BuildingB/00", keys)
            self.assertIn("space:BuildingA/00/101", keys)
            self.assertIn("space:BuildingB/00/101", keys)

    def test_vectorpdf_multipage_rooms_and_dd_mm_yyyy_dates_preserved(self):
        with SyncWorkspace() as root:
            doc = {
                "schema": "vectorpdf.drawing/1",
                "source_filename": f"{GR}_RevC.pdf",
                "sha256": SHA["gr_c"],
                "ingested_at": "2026-12-10T10:00:00Z",
                "logical_plan_candidate": GR,
                "pages": [
                    {
                        "title_block": {"fields": {"plan_id": "PRJ01-ARC-B1-00-DR-A-0001", "revision": "C",
                                                   "status": "Shared S3", "issue_date": "18.11.2026"},
                                        "raw_lines": ["OKFF +0.00"]},
                        "entities": {"rooms": [{"room_id": "101", "name": "Hall", "area_m2": "20.0"}]},
                    },
                    {
                        "title_block": {"fields": {"plan_id": "PRJ01-ARC-B1-01-DR-A-0101", "revision": "C",
                                                   "status": "Shared S3", "issue_date": "18.11.2026"}},
                        "entities": {"rooms": [{"room_id": "101", "name": "Upper Hall", "area_m2": "22.5"}]},
                    },
                ],
            }
            _put(root / "vectorpdf_out" / "GR_RevC.json", doc)
            vpdf_card = next(c for c, n in adapter_cards(Workspace.open(root)) if n.endswith("GR_RevC.json"))
            self.assertEqual(card_check.validate_card(vpdf_card), [])
            doc_claims = {c["key"]: c["value"] for c in next(s for s in vpdf_card["subjects"] if s["ref"] == "doc")["claims"]}
            self.assertEqual(doc_claims["issue_date"], "2026-11-18")
            self.assertEqual(doc_claims["finished_floor_elevation_m"], 0.0)
            spaces = [s for s in vpdf_card["subjects"] if s["type"] == "space"]
            self.assertEqual(len(spaces), 2)
            levels = sorted(next(c["value"] for c in s["claims"] if c["key"] == "level_code") for s in spaces)
            self.assertEqual(levels, ["00", "01"])

    def test_cross_storey_room_match_raises_question_and_merges_on_decision(self):
        with SyncWorkspace() as root:
            # Drawing places room 1.04 on level 02 while IFC has 1.04 on level 01 with different area
            _put(root / "vectorpdf_out" / "GR_RevC.json",
                 _drawing(f"{GR}_RevC.pdf", "PRJ01-ARC-B1-02-DR-A-0201", "C", "Shared S3", SHA["gr_c"],
                          [("1.04", "Meeting", "32.50")]))
            run_sync(root)
            reg = registry(root)
            q = next(q for q in reg["open_questions"] if q["kind"] == "cross_storey_room_match")
            self.assertIn("1.04", q["title"])
            self.assertTrue(any("32.5" in v["value"] for v in q["values"]))
            decide(root, q["id"], "same_room")
            run_sync(root)
            reg2 = registry(root)
            merged = entity(reg2, "space:01/1.04")
            self.assertEqual(merged["resolved"]["space.area_m2"]["state"], "conflict")

    def test_outlook_links_non_iso_cobie_attachment_by_filename(self):
        with SyncWorkspace() as root:
            cde_path = root / "cde_out" / "prj01.cde.json"
            cde = _json(cde_path)
            cde["containers"].append({
                "container_id": "COBIE-DOC-0042", "current_revision": "1", "current_status": "Published",
                "current_suitability": "A1", "current_phase": "Handover", "discipline": "MEP",
                "document_type": "Report", "level": "", "title": "Fridge manual",
                "revisions": [_rev("1", "Published", "A1", "Fridge_Manual.pdf", sha("fridge"))],
            })
            _put(cde_path, cde)
            mail_dir = root / "raw" / "mail"
            mail_dir.mkdir(parents=True, exist_ok=True)
            (mail_dir / "handover_fridge.md").write_text(
                "---\nsubject: Kitchen handover\nattachments:\n  - Fridge_Manual.pdf (245 KB)\n---\nSee attached.\n",
                encoding="utf-8",
            )
            run_sync(root)
            got = links(registry(root))
            self.assertIn(("container:COBIE-DOC-0042", "handover_fridge.md"), got)

    def test_duplicate_cde_revisions_preserve_both_sha_claims_and_date_only_timestamps(self):
        with SyncWorkspace() as root:
            cde_path = root / "cde_out" / "prj01.cde.json"
            cde = _json(cde_path)
            gr = next(c for c in cde["containers"] if c["container_id"] == GR)
            gr["revisions"].append({
                **_rev("B", "Shared", "S3", f"{GR}_RevB.pdf", sha("tampered_b")),
                "uploaded_at": "2026-11-15",
            })
            _put(cde_path, cde)
            cde_card = next(c for c, n in adapter_cards(Workspace.open(root)) if n.endswith(".cde.json"))
            self.assertEqual(card_check.validate_card(cde_card), [])
            rev_b = next(s for s in cde_card["subjects"] if s["ref"] == f"revision:{GR}/B")
            shas = {c["value"] for c in rev_b["claims"] if c["key"] == "artifact.sha256"}
            self.assertEqual(shas, {SHA["gr_b"], sha("tampered_b")})
            uploaded = [c for c in rev_b["claims"] if c["key"] == "uploaded_at"]
            self.assertTrue(any(c["value"] == "2026-11-15T00:00:00" and c.get("qualifiers", {}).get("tz") == "unknown" for c in uploaded))

    def test_disjoint_revit_pset_splits_are_grouped_as_warning_not_questions(self):
        with SyncWorkspace() as root:
            mpath = root / "ifc_out" / "00_manifest.json"
            manifest = _json(mpath)
            manifest["audit"] = {
                "duplicate_property_sets": {
                    "Constraints": {"elements": 40, "differing_elements": 0, "disjoint_elements": 40},
                    "Identity Data": {"elements": 40, "differing_elements": 0, "disjoint_elements": 40},
                    "Mechanical": {"elements": 249, "differing_elements": 225, "disjoint_elements": 24},
                }
            }
            _put(mpath, manifest)
            snap = build_snapshot(Workspace.open(root))
            dup_qs = [q for q in snap["questions"] if q["kind"] == "ifc_duplicate_pset"]
            self.assertEqual(len(dup_qs), 1)
            self.assertIn("'Mechanical'", dup_qs[0]["title"])
            ifc_tile = next(t for t in snap["series"] if t["tool"] == "ifc-json")
            self.assertTrue(any("disjoint copies" in w and "Constraints" in w for w in ifc_tile["warnings"]))

    def test_missing_source_sha_does_not_poison_t1_matching(self):
        with SyncWorkspace() as root:
            vpath = root / "vectorpdf_out" / "GR_RevC.json"
            doc = _json(vpath)
            doc.pop("sha256", None)
            _put(vpath, doc)
            run_sync(root)
            got = links(registry(root))
            self.assertNotEqual(got[(f"container:{GR}", f"{GR}_RevC.pdf")][0], "T1")

    def test_us_level_convention_shifts_first_floor_to_ground(self):
        self.assertEqual(card_check.parse_level_label("First Floor", convention="european")["code"], "01")
        self.assertEqual(card_check.parse_level_label("First Floor", convention="us")["code"], "00")
        self.assertEqual(card_check.parse_level_label("2nd Floor", convention="us")["code"], "01")


if __name__ == "__main__":
    unittest.main()
