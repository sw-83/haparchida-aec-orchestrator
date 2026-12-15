# SPDX-License-Identifier: Apache-2.0
"""The canonical contract kit: integrity, pin, standard-library only, consistent vocabulary."""

from __future__ import annotations

import ast
import json
import sys
import unittest

from aec_orchestrator import contract_pin
from aec_orchestrator.contract import card_check
from aec_orchestrator.kit_tools import CANONICAL_KIT

try:
    import jsonschema
except ImportError:  # optional dev dependency
    jsonschema = None


class KitIntegrityTest(unittest.TestCase):
    def test_kit_matches_manifest(self):
        self.assertEqual(card_check.verify_kit(CANONICAL_KIT), [])

    def test_pin_matches_kit_hash(self):
        kit_hash = card_check.kit_hash(CANONICAL_KIT)
        print(f"\n  contract kit hash: {kit_hash}")
        self.assertEqual(contract_pin.EXPECTED_KIT_SHA256, kit_hash)

    def test_kit_files(self):
        self.assertEqual(
            card_check.kit_file_list(CANONICAL_KIT),
            ["CARD_SPEC.md", "__init__.py", "card_check.py", "card_v1.schema.json", "context_v1.schema.json", "vocab_v1.json"],
        )

    def test_card_check_imports_standard_library_only(self):
        tree = ast.parse((CANONICAL_KIT / "card_check.py").read_text(encoding="utf-8"))
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0, "the kit must not use relative imports")
                modules.add(node.module.split(".")[0])
        stdlib = set(sys.stdlib_module_names) | {"__future__"}
        self.assertEqual(modules - stdlib, set())

    def test_no_local_paths_in_kit(self):
        for rel in card_check.kit_file_list(CANONICAL_KIT):
            text = (CANONICAL_KIT / rel).read_text(encoding="utf-8")
            self.assertNotIn("/Users/", text, rel)
            self.assertNotIn("C:\\Users", text, rel)

    @unittest.skipIf(jsonschema is None, "jsonschema not installed")
    def test_schema_files_are_valid_draft_2020_12(self):
        for name in ("card_v1.schema.json", "context_v1.schema.json"):
            schema = json.loads((CANONICAL_KIT / name).read_text(encoding="utf-8"))
            jsonschema.Draft202012Validator.check_schema(schema)


class VocabularyTest(unittest.TestCase):
    def setUp(self):
        self.vocab = card_check.vocab()

    def test_aliases_are_unambiguous_within_each_table(self):
        for table in ("status", "discipline", "document_type", "drawing_type", "area_basis"):
            seen: dict[str, str] = {}
            for value in self.vocab[table]["enum"]:
                seen.setdefault(card_check.normalize_text(value), value)
            for value, aliases in self.vocab[table].get("aliases", {}).items():
                self.assertIn(value, self.vocab[table]["enum"], f"{table}: alias group {value} is not an enum value")
                for alias in aliases:
                    key = card_check.normalize_text(alias)
                    if key in seen:
                        self.assertEqual(seen[key], value, f"{table}: alias '{alias}' maps to {seen[key]} and {value}")
                    seen[key] = value

    def test_level_words_are_unambiguous(self):
        seen: dict[str, str] = {}
        for cls, words in self.vocab["level_code"]["words"].items():
            for w in words:
                key = card_check.normalize_text(w)
                self.assertNotIn(key, seen, f"level word '{w}' in {cls} and {seen.get(key)}")
                seen[key] = cls

    def test_mapped_values_are_enum_members(self):
        disciplines = set(self.vocab["discipline"]["enum"])
        for table in self.vocab["role_code_tables"].values():
            self.assertLessEqual(set(table["codes"].values()), disciplines)
        self.assertLessEqual(set(self.vocab["discipline"]["hierarchy"]) | set(self.vocab["discipline"]["hierarchy"].values()), disciplines)
        self.assertLessEqual(set(self.vocab["document_type"]["iso_type_codes"].values()), set(self.vocab["document_type"]["enum"]))

    def test_claim_keys_reference_existing_tables(self):
        for key, spec in self.vocab["claim_keys"].items():
            if spec["type"] in ("enum", "pattern"):
                self.assertIn(spec["table"], self.vocab, key)
            self.assertTrue(
                set(spec["subjects"]) <= {"container", "revision", "site", "building", "facility", "storey", "space", "issue", "validation_check"},
                key,
            )


if __name__ == "__main__":
    unittest.main()
