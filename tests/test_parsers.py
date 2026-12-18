# SPDX-License-Identifier: Apache-2.0
"""Shared normalizers in the kit: levels, elevations, numbers, names, vocabulary matching."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from aec_orchestrator.contract import card_check as c


class LevelLabelTest(unittest.TestCase):
    CASES = [
        # German (cde register, FZK-Haus), Dutch (Schependomlaan), English
        ("EG", "00", False), ("Erdgeschoss", "00", False), ("01.OG", "01", False), ("1. Obergeschoss", "01", False),
        ("OG 2", "02", False), ("1OG", "01", False), ("2.UG", "B2", False), ("Untergeschoss", "B1", False),
        ("Keller", "B1", False), ("Dach", "RF", False), ("00 begane grond", "00", False),
        ("01 eerste verdieping", "01", False), ("04 dak", "RF", False), ("Ground Floor", "00", False),
        ("First Floor", "01", False), ("B1", "B1", False), ("RF", "RF", False), ("1", "01", False), ("-1", "B1", False),
        # ambiguous labels are resolved later by elevation order or by the user
        ("Dachgeschoss", None, True), ("Level 1", None, True), ("T/FDN", None, True), ("Galerie", None, True),
        ("OG", "01", True),
    ]

    def test_cases(self):
        for label, code, ambiguous in self.CASES:
            with self.subTest(label=label):
                got = c.parse_level_label(label)
                self.assertEqual(got["code"], code)
                self.assertEqual(got["ambiguous"], ambiguous)

    def test_unrecognized_and_empty(self):
        self.assertEqual(c.parse_level_label("Besprechung")["rule"], "unrecognized")
        self.assertEqual(c.parse_level_label("")["rule"], "empty")
        self.assertEqual(c.parse_level_label(None)["rule"], "empty")


class KitCorrectionsTest(unittest.TestCase):
    """Values the kit of hub 0.1.0 misread."""

    def test_separate_numbers_are_not_joined(self):
        cases = {"21.20\n22.30": 21.2, "12\n34": 12, "12\t34": 12, "10 20": 10, "3 1/2": 3, "Zimmer 12 3": 12,
                 "1 234": 1234, "1 234 567,5": 1234567.5, "- 3,5": -3.5, "\u22123,5": -3.5, "1234 567": 1234}
        for raw, value in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(c.parse_number(raw), value)

    def test_whole_numbers_with_groups_in_elevations(self):
        cases = {"OKFF +3 200 mm": 3.2, "+1 200 mm": 1.2, "+1'200 mm": 1.2, "OKFF +3.200 mm": 3.2, "+3,200 mm": 3.2, "OKFF 1'234": 1234,
                 "OKFF +1 234 m": 1234, "OKFF +3.200": 3.2, "+12.5 mm": 0.0125, "FFL +3 100": 3, "OKFF +3\n200 mm": 3}
        for raw, value in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(c.parse_elevation(raw)["value_m"], value)

    def test_a_negation_covers_the_whole_phrase(self):
        for raw in ("not issued for construction", "nicht zur Ausführung", "nicht für Ausführung", "no longer approved", "nicht mehr freigegeben",
                    "not formally approved", "isn't approved", "Final, not approved", "Approved - not published"):
            with self.subTest(raw=raw):
                self.assertNotEqual(c.match_phrase("status", raw)[0], "published")
        self.assertEqual(c.match_phrase("status", "Shared, not yet published")[0], "shared")
        self.assertEqual(c.match_phrase("status", "Plan T approved")[0], "published")

    def test_storey_written_as_an_ordinal_after_a_building_word(self):
        cases = {"Haus 2.OG": "02", "Haus 2. OG": "02", "Haus 2. OG 3": "03", "Treppenhaus 2 OG 1": "01", "Halle 3 UG 1": "B1"}
        for raw, code in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(c.parse_level_label(raw)["code"], code)

    def test_removable_drives_on_linux_are_local_paths(self):
        self.assertTrue(c.has_local_path("see /run/media/username/stick/plan.pdf"))

    def test_the_number_of_a_building_is_not_a_storey(self):
        cases = {"Haus 2 OG 3": "03", "Bauteil 2 UG 1": "B1", "Haus 2 EG": "00", "Gebäude 4, 1. OG": "01", "Bauteil 2 UG": "B1",
                 "Building 3 2nd floor": "02", "2. OG Haus 5": "02", "Haus 2, Dach": "RF", "OG 2": "02", "3. Obergeschoss": "03"}
        for label, code in cases.items():
            with self.subTest(label):
                self.assertEqual(c.parse_level_label(label)["code"], code)
        for label in ("Haus 2 OG", "OG Haus 2"):
            with self.subTest(label):
                self.assertTrue(c.parse_level_label(label)["ambiguous"])
        self.assertEqual(c.parse_level_label("Haus 2")["rule"], "unrecognized")

    def test_thousands_marks(self):
        cases = {"1'234.50": 1234.5, "1\u2019234.50": 1234.5, "1\u202f234,5": 1234.5, "1\u2009234,5": 1234.5, "1\u00a0234,5": 1234.5,
                 "12'345'678": 12345678.0, "21.20": 21.2}
        for raw, value in cases.items():
            with self.subTest(raw):
                self.assertAlmostEqual(c.parse_number(raw), value)
        self.assertEqual(c.parse_number("12'6\""), 12.0)  # feet and inches are no thousands

    def test_elevations_above_a_thousand(self):
        cases = {"+1.234,50 m \u00fc. NN": 1234.5, "OKFF +1'234.50": 1234.5, "EL 1 234,50": 1234.5, "+3.20": 3.2, "+3,200": 3.2, "FFL +12.345": 12.345}
        for raw, value in cases.items():
            with self.subTest(raw):
                self.assertAlmostEqual(c.parse_elevation(raw)["value_m"], value)

    def test_dates_with_a_time(self):
        for raw in ("2026-11-18T10:00:00Z", "2026-11-18T23:30:00+01:00", "2026-11-18 10:00", "18.11.2026 10:00"):
            with self.subTest(raw):
                self.assertEqual(c.parse_date(raw), "2026-11-18")
        self.assertIsNone(c.parse_date("2026-11-181"))

    def test_a_negated_word_is_no_match(self):
        for raw in ("Nicht freigegeben", "not approved", "not yet approved", "noch nicht genehmigt", "niet gepubliceerd"):
            with self.subTest(raw):
                self.assertEqual(c.match_phrase("status", raw), (None, None))
        self.assertEqual(c.match_phrase("status", "Nicht freigegeben, in Bearbeitung")[0], "wip")
        self.assertEqual(c.match_phrase("status", "Plan approved")[0], "published")
        self.assertEqual(c.match_phrase("status", "Plan no 5 approved")[0], "published")

    def test_more_private_text_is_found(self):
        self.assertTrue(c.has_local_path("see /media/kim/plan.pdf"))
        self.assertEqual(c.redact_local_paths("see /media/kim/plan.pdf"), "see plan.pdf")
        self.assertFalse(c.has_local_path("https://example.org/media/plan.pdf"))
        self.assertFalse(c.has_local_path("sheets/media/plan.pdf"))
        for text in ("kim@b\u00fcro-beispiel.example", "j\u00f6rg@example.org", "kim@example.org"):
            with self.subTest(text):
                self.assertTrue(c.EMAIL_RE.search(text))
        self.assertFalse(c.EMAIL_RE.search("3 @ 4.50 m"))


class ElevationTest(unittest.TestCase):
    def test_cases(self):
        cases = {
            "OKFF +3.20": ("ffl", 3.2), "FFL -2,80": ("ffl", -2.8), "UKRD +2.95": ("soffit", 2.95),
            "±0.00": ("relative", 0.0), "+3.20 m ü. NN": ("absolute", 3.2), "OKRF +3200 mm": ("structural", 3.2),
            "Room 1.04 Meeting NRF 21.20 m2 OKFF +3.20": ("ffl", 3.2), "Level +3.20": ("relative", 3.2),
        }
        for raw, (kind, value) in cases.items():
            with self.subTest(raw=raw):
                got = c.parse_elevation(raw)
                self.assertEqual((got["kind"], got["value_m"]), (kind, value))

    def test_plain_numbers_are_not_elevations(self):
        self.assertIsNone(c.parse_elevation("Room 1.04 NRF 21.20 m2"))
        self.assertIsNone(c.parse_elevation(None))


class NumberScaleDateTest(unittest.TestCase):
    def test_numbers(self):
        cases = {"21,20": 21.2, "21.20": 21.2, "1.234,56": 1234.56, "1,234.56": 1234.56, "3.55 m": 3.55, "-2,80": -2.8,
                 "1 234,5": 1234.5, "−1.5": -1.5, 7: 7.0}
        for raw, value in cases.items():
            with self.subTest(raw=raw):
                self.assertAlmostEqual(c.parse_number(raw), value)
        self.assertIsNone(c.parse_number("n/a"))
        self.assertIsNone(c.parse_number(True))

    def test_scales(self):
        self.assertEqual(c.parse_scale("1:100"), 100)
        self.assertEqual(c.parse_scale("M 1 : 50"), 50)
        self.assertIsNone(c.parse_scale("1/8\" = 1'-0\""))
        self.assertIsNone(c.parse_scale("11:30"))

    def test_dates(self):
        self.assertEqual(c.parse_date("18.11.2026"), "2026-11-18")
        self.assertEqual(c.parse_date("2026-11-18"), "2026-11-18")
        self.assertEqual(c.parse_date("18/11/2026"), "2026-11-18")
        self.assertIsNone(c.parse_date("05/06/2026"))  # day and month cannot be told apart
        self.assertIsNone(c.parse_date("31.02.2026"))

    def test_timestamps_keep_unknown_zones(self):
        self.assertEqual(c.normalize_timestamp("2016-12-21T17:54:06"), ("2016-12-21T17:54:06", {"tz": "unknown"}))
        self.assertEqual(c.normalize_timestamp("2026-04-05T02:00:00+02:00"), ("2026-04-05T00:00:00Z", {}))
        self.assertEqual(c.normalize_timestamp("bogus"), (None, {}))

    def test_round_si(self):
        self.assertEqual(c.round_si(25.2088935), 25.2089)
        self.assertEqual(str(c.round_si(-0.00001)), "0.0")


class GeneratedAtTest(unittest.TestCase):
    def test_explicit_value(self):
        self.assertEqual(c.resolve_generated_at("2026-12-06T12:00:00Z"), "2026-12-06T12:00:00Z")
        self.assertEqual(c.resolve_generated_at("2026-12-06T13:00:00+01:00"), "2026-12-06T12:00:00Z")
        self.assertEqual(c.resolve_generated_at("2026-12-06"), "2026-12-06T00:00:00Z")
        with self.assertRaises(ValueError):
            c.resolve_generated_at("yesterday")

    def test_source_date_epoch(self):
        with mock.patch.dict(os.environ, {"SOURCE_DATE_EPOCH": "1765022400"}):
            self.assertEqual(c.resolve_generated_at(), "2025-12-06T12:00:00Z")

    def test_now_has_z_suffix(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SOURCE_DATE_EPOCH", None)
            self.assertRegex(c.resolve_generated_at(), r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class NamesTest(unittest.TestCase):
    def test_iso19650(self):
        self.assertEqual(
            c.parse_iso19650("prj01-arc-b1-01-dr-a-0101"),
            {"project": "PRJ01", "originator": "ARC", "volume": "B1", "level": "01", "type": "DR", "role": "A", "number": "0101"},
        )
        self.assertIsNone(c.parse_iso19650("PRJ01-ARC-B1-01-GR-0101"))  # 6 fields: the vectorpdf fixture style
        self.assertIsNone(c.parse_iso19650("AC20-FZK-Haus"))

    def test_container_from_filename(self):
        cases = {
            "PRJ01-ARC-B1-01-DR-A-0101_C01.pdf": ("PRJ01-ARC-B1-01-DR-A-0101", "C01"),
            "PRJ01-ARC-B1-01-DR-A-0101.pdf": ("PRJ01-ARC-B1-01-DR-A-0101", None),
            "PRJ01-ARC-B1-01-GR-0101_RevC.pdf": ("PRJ01-ARC-B1-01-GR-0101", "C"),
            "PRJ01-ARC-B1-01-GR-0101_IndexC.pdf": ("PRJ01-ARC-B1-01-GR-0101", "C"),
            "SITE-ARC-0101_C01.pdf": ("SITE-ARC-0101", "C01"),
            "Plan_P02.01.pdf": ("Plan", "P02.01"),
            "Plan Rev B.pdf": ("Plan", "B"),
            "Grundriss_EG.pdf": ("Grundriss_EG", None),
            "House_Floor_Plans_02.pdf": ("House_Floor_Plans_02", None),
            "AC20-FZK-Haus.ifc": ("AC20-FZK-Haus", None),
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(c.container_from_filename(name), expected)


class VocabularyMatchTest(unittest.TestCase):
    def test_match_phrase(self):
        cases = [
            ("status", "Shared S3", "shared"), ("status", "Vorabzug (WIP)", "wip"), ("status", "Freigegeben", "published"),
            ("status", "Zur Prüfung", "shared"), ("status", "superseded", "archived"),
            ("drawing_type", "Floor Plan / General Arrangement", "floor_plan"),
            ("drawing_type", "Structural / Reinforcement", "reinforcement"), ("drawing_type", "Grundriss 1. OG", "floor_plan"),
            ("discipline", "Architektur", "architecture"), ("discipline", "ARC", "architecture"),
            ("discipline", "interior_furniture", "interior"), ("discipline", "site_civil", "civil"),
            ("document_type", "FireSafetyReport", "report"), ("document_type", "BIM_IFC", "model"),
            ("document_type", "Grundriss", "drawing"), ("area_basis", "NRF", "net_floor_area"),
            ("area_basis", "NetFloorArea", "net_floor_area"), ("area_basis", "BGF", "gross_floor_area"),
        ]
        for table, raw, value in cases:
            with self.subTest(table=table, raw=raw):
                self.assertEqual(c.match_phrase(table, raw)[0], value)
        self.assertEqual(c.match_phrase("status", "no status here"), (None, None))

    def test_lookup_is_exact(self):
        self.assertEqual(c.lookup("discipline", "Tragwerksplanung"), "structural")
        self.assertIsNone(c.lookup("discipline", "Tragwerksplanung Los 2"))

    def test_suitability_and_status(self):
        self.assertEqual(c.suitability_code("Shared S3"), "S3")
        self.assertEqual(c.status_from_suitability("S0"), "wip")
        self.assertEqual(c.status_from_suitability("S4"), "shared")
        self.assertEqual(c.status_from_suitability("A2"), "published")
        self.assertEqual(c.status_from_suitability("CR"), "published")
        self.assertIsNone(c.status_from_suitability(None))

    def test_role_codes(self):
        self.assertEqual(c.discipline_from_role("A"), "architecture")
        self.assertIsNone(c.discipline_from_role("F"))  # ambiguous across annexes
        self.assertEqual(c.discipline_from_role("F", "uk_na_2018"), "facilities_management")
        self.assertEqual(c.discipline_from_role("f", overrides={"F": "fire_safety"}), "fire_safety")

    def test_document_type_from_iso_type(self):
        self.assertEqual(c.document_type_from_iso_type("DR"), "drawing")
        self.assertEqual(c.document_type_from_iso_type("m3"), "model")
        self.assertEqual(c.document_type_from_iso_type("GR", overrides={"GR": ["drawing", "floor_plan"]}), "drawing")
        self.assertIsNone(c.document_type_from_iso_type("GR"))

    def test_compatible_hierarchy(self):
        self.assertTrue(c.compatible("discipline", "mechanical", "mep"))
        self.assertTrue(c.compatible("discipline", "mep", "electrical"))
        self.assertFalse(c.compatible("discipline", "mechanical", "electrical"))
        self.assertFalse(c.compatible("discipline", "architecture", "structural"))


if __name__ == "__main__":
    unittest.main()
