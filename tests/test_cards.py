# SPDX-License-Identifier: Apache-2.0
"""Card validation: example cards, schema agreement with the reference jsonschema library, semantic checks."""

from __future__ import annotations

import copy
import json
import random
import unittest

from card_examples import all_cards, mutated
from aec_orchestrator.contract import card_check

try:
    import jsonschema
except ImportError:  # optional dev dependency
    jsonschema = None


def _claim(card, ref, key):
    for s in card["subjects"]:
        if s["ref"] == ref:
            for c in s["claims"]:
                if c["key"] == key:
                    return c
    raise KeyError((ref, key))


# Structural mutations: each must fail the JSON Schema.
SCHEMA_MUTATIONS = {
    "missing_producer": lambda c: c.pop("producer"),
    "wrong_schema_const": lambda c: c.update(schema="haparchida.card/2"),
    "bad_card_id": lambda c: c.update(card_id="card_XYZ"),
    "extra_top_key": lambda c: c.update(extra=1),
    "bad_generated_at": lambda c: c["producer"].update(generated_at="2026-12-06T12:00:00+00:00"),
    "bad_tool_name": lambda c: c["producer"].update(tool="ifc-json"),
    "bad_sha": lambda c: c["source"].update(sha256="ABC"),
    "path_in_filename": lambda c: c["source"].update(filename="plans/a.pdf"),
    "absolute_output_path": lambda c: c["outputs"][0].update(path="/tmp/x.json"),
    "parent_output_path": lambda c: c["outputs"][0].update(path="../x.json"),
    "windows_output_path": lambda c: c["outputs"][0].update(path="C:/x.json"),
    "size_as_string": lambda c: c["source"].update(size_bytes="12"),
    "bad_subject_type": lambda c: c["subjects"][0].update(type="element"),
    "claim_missing_evidence": lambda c: c["subjects"][0]["claims"][0].pop("evidence"),
    "bad_confidence": lambda c: c["subjects"][0]["claims"][0].update(confidence="certain"),
    "bad_origin": lambda c: c["subjects"][0]["claims"][0].update(origin="proposed"),
    "bad_unit": lambda c: c["subjects"][0]["claims"][0].update(unit="km"),
    "bad_key_format": lambda c: c["subjects"][0]["claims"][0].update(key="Status"),
    "bad_relation": lambda c: c["relations"].append({"from": "a", "rel": "near", "to": "b"}),
    "bad_context": lambda c: c.update(context={"registry_sha256": "x", "registry_generated_at": "now"}),
    "warning_not_string": lambda c: c["warnings"].append(3),
}


class ExampleCardsTest(unittest.TestCase):
    def test_examples_are_valid(self):
        for name, card in all_cards().items():
            with self.subTest(card=name):
                self.assertEqual(card_check.validate_card(card), [])

    def test_card_id_formula(self):
        card = all_cards()["ifc"]
        self.assertEqual(card["card_id"], card_check.card_id("haparchida-ifc-json", card["source"]["sha256"]))
        self.assertEqual(card["source"]["doc_id"], "ea6f04eaf92f")

    def test_finalize_is_deterministic(self):
        card = all_cards()["vectorpdf"]
        shuffled = copy.deepcopy(card)
        rng = random.Random(7)
        rng.shuffle(shuffled["subjects"])
        for s in shuffled["subjects"]:
            rng.shuffle(s["claims"])
        shuffled["relations"].append(dict(shuffled["relations"][0]))  # duplicate relation is removed
        card_check.finalize_card(shuffled)
        self.assertEqual(card_check.json_text(shuffled), card_check.json_text(card))

    def test_json_text_format(self):
        text = card_check.json_text(all_cards()["cde"])
        self.assertTrue(text.endswith("}\n"))
        self.assertEqual(json.loads(text), all_cards()["cde"])


class SchemaAgreementTest(unittest.TestCase):
    """The kit's small validator must agree with the reference implementation."""

    def _cases(self):
        for name, card in all_cards().items():
            yield f"{name}:valid", card, True
            for mname, fn in SCHEMA_MUTATIONS.items():
                yield f"{name}:{mname}", mutated(card, fn), False

    def test_kit_validator_flags_every_mutation(self):
        for label, card, valid in self._cases():
            with self.subTest(case=label):
                errors = card_check.validate_schema(card, card_check.card_schema())
                self.assertEqual(errors == [], valid, errors)

    @unittest.skipIf(jsonschema is None, "jsonschema not installed")
    def test_agrees_with_jsonschema(self):
        reference = jsonschema.Draft202012Validator(card_check.card_schema())
        for label, card, _ in self._cases():
            with self.subTest(case=label):
                ours = card_check.validate_schema(card, card_check.card_schema()) == []
                theirs = not list(reference.iter_errors(card))
                self.assertEqual(ours, theirs)

    def test_unknown_keywords_raise(self):
        with self.assertRaises(ValueError):
            card_check.validate_schema({}, {"type": "object", "minProperties": 1})


class SemanticChecksTest(unittest.TestCase):
    """Schema-valid cards that break the contract rules."""

    def assertProblem(self, card, fragment):
        self.assertEqual(card_check.validate_schema(card, card_check.card_schema()), [], "mutation must stay schema-valid")
        problems = card_check.validate_card(card)
        self.assertTrue(any(fragment in p for p in problems), problems)

    def test_wrong_card_id(self):
        card = mutated(all_cards()["ifc"], lambda c: c.update(card_id="card_" + "0" * 16))
        self.assertProblem(card, "card_id")

    def test_wrong_doc_id(self):
        card = mutated(all_cards()["ifc"], lambda c: c["source"].update(doc_id="0" * 12))
        self.assertProblem(card, "doc_id")

    def test_unknown_key(self):
        card = mutated(all_cards()["ifc"], lambda c: c["subjects"][0]["claims"][0].update(key="colour"))
        self.assertProblem(card, "unknown claim key")

    def test_extension_key_is_allowed(self):
        card = mutated(all_cards()["ifc"], lambda c: c["subjects"][0]["claims"][0].update(key="x.haparchida-ifc-json.audit_bucket"))
        self.assertEqual(card_check.validate_card(card), [])

    def test_key_on_wrong_subject(self):
        def fn(c):
            _claim(c, "room:1.04", "space.name")["key"] = "storey.name"
        self.assertProblem(mutated(all_cards()["vectorpdf"], fn), "not allowed on a space")

    def test_enum_must_be_canonical_english(self):
        def fn(c):
            _claim(c, "doc", "status")["value"] = "Published"
        self.assertProblem(mutated(all_cards()["vectorpdf"], fn), "not a valid enum")

    def test_level_code_pattern(self):
        def fn(c):
            _claim(c, "container:PRJ01-ARC-B1-01-DR-A-0101", "level_code")["value"] = "01.OG"
        self.assertProblem(mutated(all_cards()["cde"], fn), "not a valid pattern")

    def test_unit_required_for_area(self):
        def fn(c):
            _claim(c, "room:1.04", "space.area_m2").pop("unit")
        self.assertProblem(mutated(all_cards()["vectorpdf"], fn), "unit")

    def test_number_type(self):
        def fn(c):
            _claim(c, "room:1.04", "space.area_m2")["value"] = "21.20"
        self.assertProblem(mutated(all_cards()["vectorpdf"], fn), "not a valid number")

    def test_naive_datetime_needs_tz_qualifier(self):
        ref = "rev:PRJ01-ARC-B1-01-DR-A-0101@C01#cde_fixture_a_thinkproject_de"

        def fn(c):
            claim = _claim(c, ref, "uploaded_at")
            claim["value"] = "2026-04-05T00:00:00"
            claim.pop("qualifiers")
        self.assertProblem(mutated(all_cards()["cde"], fn), "not a valid datetime")

    def test_null_value_is_allowed(self):
        card = all_cards()["ifc"]
        self.assertIsNone(_claim(card, "storey:273g3wqLzDtfYIl7qqkgcO", "level_code")["value"])
        self.assertEqual(card_check.validate_card(card), [])

    def test_relation_to_unknown_ref(self):
        card = mutated(all_cards()["vectorpdf"], lambda c: c["relations"].append({"from": "room:9.99", "rel": "shown_on", "to": "doc"}))
        self.assertProblem(card, "not a subject ref")

    def test_duplicate_refs(self):
        card = mutated(all_cards()["vectorpdf"], lambda c: c["subjects"].append(copy.deepcopy(c["subjects"][0])))
        self.assertProblem(card, "unique")

    def test_no_email(self):
        def fn(c):
            _claim(c, "doc", "revision")["raw"] = "C (m.mustermann@example.com)"
        self.assertProblem(mutated(all_cards()["vectorpdf"], fn), "e-mail")

    def test_no_absolute_path(self):
        def fn(c):
            _claim(c, "doc", "revision")["raw"] = "/Users/username/plan.pdf"
        self.assertProblem(mutated(all_cards()["vectorpdf"], fn), "absolute path")


class ContextSchemaTest(unittest.TestCase):
    def test_minimal_registry_view(self):
        registry = {
            "schema": "haparchida.registry/1",
            "producer": {"tool": "haparchida-aec-orchestrator", "version": "0.1.0", "schema": "haparchida.registry/1",
                         "generated_at": "2026-12-06T12:00:00Z"},
            "entities": [{"key": "container:PRJ01-ARC-B1-01-DR-A-0101", "type": "container",
                          "resolved": {"status": {"value": None, "state": "conflict", "claims": ["a", "b"], "question_id": "Q-4f2a91c0"},
                                       "level_code": {"value": "01", "state": "agreed", "confidence": "high"}},
                          "links": [{"rel": "has_artifact", "to": "sha256:" + "a" * 64, "method": "match.T1_sha256", "confidence": "exact"}]}],
            "open_questions": [{"question_id": "Q-4f2a91c0", "kind": "conflict", "entity": "container:PRJ01-ARC-B1-01-DR-A-0101",
                                "key": "status", "options": []}],
        }
        self.assertEqual(card_check.validate_context(registry), [])
        bad = copy.deepcopy(registry)
        bad["entities"][0]["resolved"]["status"]["state"] = "guessed"
        self.assertNotEqual(card_check.validate_context(bad), [])
        if jsonschema is not None:
            ref = jsonschema.Draft202012Validator(card_check.context_schema())
            self.assertFalse(list(ref.iter_errors(registry)))
            self.assertTrue(list(ref.iter_errors(bad)))


if __name__ == "__main__":
    unittest.main()
