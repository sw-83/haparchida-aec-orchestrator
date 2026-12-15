# SPDX-License-Identifier: Apache-2.0
"""Tests: European National Annexes, multilingual levels/areas, project_profile, georef alignment, and legal provenance."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import jsonschema

from aec_orchestrator.contract import card_check
from aec_orchestrator.monitor import collect, decisions
from aec_orchestrator.project_profile import load_project_profile, validate_project_profile
from aec_orchestrator.sync import discover as disc_mod
from aec_orchestrator.sync import registry as reg_mod


def _write(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


class WaveBEuropeanTests(unittest.TestCase):
    def test_european_national_annex_packs_and_multilingual_levels(self) -> None:
        self.assertEqual(card_check.discipline_from_role("F", table="uk_na_2018"), "facilities_management")
        self.assertEqual(card_check.discipline_from_role("F", table="de_din_spec_91391"), "fire_safety")
        self.assertEqual(card_check.discipline_from_role("B", table="at_oenorm_a6241"), "fire_safety")
        self.assertEqual(card_check.discipline_from_role("B", table="ch_sia_2051"), "structural")
        self.assertEqual(card_check.discipline_from_role("CVC", table="fr_xp_p07_150"), "mechanical")
        self.assertEqual(card_check.discipline_from_role("C", table="nl_ils"), "structural")

        # Multilingual level labels (FR, NL, IT, ES, Nordic)
        self.assertEqual(card_check.parse_level_label("RDC")["code"], "00")
        self.assertEqual(card_check.parse_level_label("R+2")["code"], "02")
        self.assertEqual(card_check.parse_level_label("R-1")["code"], "B1")
        self.assertEqual(card_check.parse_level_label("Sous-sol 2")["code"], "B2")
        self.assertEqual(card_check.parse_level_label("BG")["code"], "00")
        self.assertEqual(card_check.parse_level_label("Piano Terra")["code"], "00")
        self.assertEqual(card_check.parse_level_label("Planta Baja")["code"], "00")
        self.assertEqual(card_check.parse_level_label("Plan 0")["code"], "00")

        # European area standards and vertical datums
        self.assertEqual(card_check.lookup("area_basis", "NIA"), "net_floor_area")
        self.assertEqual(card_check.lookup("area_basis", "IPMS 2"), "gross_floor_area")
        self.assertEqual(card_check.lookup("area_basis", "NEN 2580 BVO"), "gross_floor_area")
        self.assertEqual(card_check.lookup("area_basis", "SIA 416 HNF"), "net_floor_area")
        self.assertEqual(card_check.parse_elevation("+45.20 m NAP")["kind"], "absolute")
        self.assertEqual(card_check.parse_elevation("+12.40 m NGF")["kind"], "absolute")
        self.assertEqual(card_check.parse_elevation("+8.50 m ODN")["kind"], "absolute")

    def test_project_profile_drives_cde_annex_custom_regex_and_legal_provenance(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(
                root / "_orchestrator/project_profile.json",
                {
                    "schema": "haparchida.project_profile/1",
                    "national_annex": "de_din_spec_91391",
                    "phase_template": "eu_dbl_lifecycle",
                    "area_standard": "din_277",
                    "vertical_datum": "dhhn2016",
                    "provenance_salt": "eu-campus-2026",
                },
            )
            prof = load_project_profile(root)
            self.assertEqual(validate_project_profile(prof), [])
            self.assertEqual(prof["national_annex"], "de_din_spec_91391")

            _write(
                root / "cde_out/eu.cde.json",
                {
                    "schema": "cde.project/1",
                    "generated_at": "2026-12-13T10:00:00Z",
                    "containers": [
                        {
                            "container_id": "EU01-BSK-B1-00-RP-F-0001",
                            "title": "Fire Safety Concept",
                            "current_revision": "C01",
                            "current_status": "Published",
                            "revisions": [
                                {
                                    "revision_id": "C01",
                                    "status": "Published",
                                    "filename": "EU01-BSK-B1-00-RP-F-0001_C01.pdf",
                                    "sha256": "a" * 64,
                                    "organization": "BSK_GMBH",
                                    "approved_by": "jane.doe@example.invalid",
                                    "contractual_role": "appointing_party",
                                }
                            ],
                        }
                    ],
                },
            )
            ws = collect.Workspace.open(root)
            entries = disc_mod(ws)
            self.assertEqual(len(entries), 1)
            card = entries[0]["card"]
            # Must validate cleanly with zero raw email/PII leaks!
            self.assertEqual(card_check.validate_card(card), [])
            self.assertNotIn("jane.doe@example.invalid", json.dumps(card))

            c_subj = next(s for s in card["subjects"] if s["type"] == "container")
            disc = next(c["value"] for c in c_subj["claims"] if c["key"] == "discipline")
            self.assertEqual(disc, "fire_safety")

            r_subj = next(s for s in card["subjects"] if s["type"] == "revision")
            r_claims = {c["key"]: c["value"] for c in r_subj["claims"]}
            self.assertEqual(r_claims["provenance.originator_org"], "BSK_GMBH")
            self.assertEqual(r_claims["provenance.contractual_role"], "appointing_party")
            self.assertTrue(r_claims["provenance.actor_hash"].startswith("role:appointing_party#"))

    def test_federated_ifc_georeferencing_mismatch_and_ifc43_facility(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for folder, fname, epsg, vdatum, easting, ifc_cls in [
                ("bridge_arc", "BRG-ARC-ZZ-XX-M3-A-0001.ifc", "EPSG:25832", "DHHN2016", 356000.0, "IfcBridge"),
                ("bridge_str", "BRG-STR-ZZ-XX-M3-S-0001.ifc", "EPSG:25833", "DHHN92", 356002.5, "IfcBridge"),
            ]:
                _write(
                    root / f"ifc_out/{folder}/00_manifest.json",
                    {
                        "format": "haparchida-ifc-manifest",
                        "source": {"filename": fname, "sha256": (folder[7] * 64)[:64].ljust(64, "b"), "schema": "IFC4X3_ADD2"},
                        "units": {"length_to_meter_scale": 1.0, "area_to_m2_scale": 1.0},
                        "georeferencing": {
                            "projected_crs": [{"Name": epsg, "VerticalDatum": vdatum}],
                            "map_conversions": [{"Eastings": easting, "Northings": 5645000.0, "OrthogonalHeight": 52.3}],
                            "sites": [],
                            "has_map_conversion": True,
                        },
                        "spatial_tree": [
                            {
                                "ifc_class": "IfcProject",
                                "global_id": "P0",
                                "name": "Bridge",
                                "children": [
                                    {"ifc_class": ifc_cls, "global_id": f"F_{folder}", "name": "RhineBridge", "children": []}
                                ],
                            }
                        ],
                    },
                )
            ws = collect.Workspace.open(root)
            reg = reg_mod.build_registry(ws, disc_mod(ws), [])
            jsonschema.validate(instance=reg, schema=card_check.context_schema())
            self.assertEqual(card_check.validate_context(reg), [])
            geo_qs = [q for q in reg["open_questions"] if q["kind"] == "georeferencing_mismatch"]
            geo_keys = {q["key"] for q in geo_qs}
            self.assertIn("geo.crs_epsg", geo_keys)
            self.assertIn("geo.vertical_datum", geo_keys)
            self.assertIn("geo.eastings", geo_keys)

            # Verify IFC 4.3 facility claims emitted cleanly
            entries = disc_mod(ws)
            for e in entries:
                self.assertEqual(card_check.validate_card(e["card"]), [])
                doc_claims = {c["key"]: c["value"] for c in e["card"]["subjects"][0]["claims"]}
                self.assertEqual(doc_claims["facility.id"], "RhineBridge")
                self.assertEqual(doc_claims["facility.ifc_class"], "IfcBridge")
                self.assertEqual(doc_claims["geo.lo_georef"], "LoGeoRef50")

    def test_decision_provenance_records_role_rationale_evidence_and_blocks_pii(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = collect.Workspace.open(Path(td))
            q = {"id": "Q-11223344", "kind": "georeferencing_mismatch", "tool": "aec-orchestrator",
                 "title": "CRS mismatch", "source": "site:project", "values": []}
            entry, appended = decisions.record_decision(
                ws,
                q,
                value="EPSG:25832",
                note="Confirmed with licensed surveyor",
                actor_role="lead_appointed_party",
                rationale_code="datum_reconciliation",
                evidence_refs=["container:BRG-ARC-ZZ-XX-M3-A-0001"],
            )
            self.assertTrue(appended)
            self.assertEqual(entry["actor_role"], "lead_appointed_party")
            self.assertEqual(entry["rationale_code"], "datum_reconciliation")
            self.assertEqual(entry["evidence_refs"], ["container:BRG-ARC-ZZ-XX-M3-A-0001"])

            with self.assertRaises(ValueError):
                decisions.record_decision(
                    ws, q, value="EPSG:25832", evidence_refs=["mailto:secret@example.com"]
                )


if __name__ == "__main__":
    unittest.main()
