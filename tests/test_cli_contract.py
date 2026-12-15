# SPDX-License-Identifier: Apache-2.0
"""CLI: contract verify/export/check and card validation, run in temporary folders."""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from card_examples import all_cards
from aec_orchestrator.cli import main
from aec_orchestrator.contract import card_check
from aec_orchestrator.kit_tools import CANONICAL_KIT


def run(*argv: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue() + err.getvalue()


class ContractCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "haparchida-demo-json"
        self.kit = self.repo / "demo_json" / "contract"

    def tearDown(self):
        self.tmp.cleanup()

    def _export_with_pin(self):
        code, _ = run("contract", "export", "--to", str(self.kit))
        self.assertEqual(code, 0)
        (self.kit.parent / "contract_pin.py").write_text(
            f'EXPECTED_KIT_SHA256 = "{card_check.kit_hash(CANONICAL_KIT)}"\n', encoding="utf-8"
        )

    def test_verify_canonical(self):
        code, out = run("contract", "verify")
        self.assertEqual(code, 0, out)
        self.assertIn(card_check.kit_hash(CANONICAL_KIT), out)

    def test_export_then_check_passes(self):
        self._export_with_pin()
        code, out = run("contract", "check", "--repo", str(self.repo))
        self.assertEqual(code, 0, out)
        self.assertEqual(card_check.verify_kit(self.kit), [])

    def test_check_detects_edited_copy(self):
        self._export_with_pin()
        vocab = self.kit / "vocab_v1.json"
        vocab.write_text(vocab.read_text(encoding="utf-8").replace('"wip"', '"draft"', 1), encoding="utf-8")
        code, out = run("contract", "check", "--repo", str(self.repo))
        self.assertEqual(code, 1)
        self.assertIn("vocab_v1.json", out)

    def test_check_detects_wrong_or_missing_pin(self):
        self._export_with_pin()
        (self.kit.parent / "contract_pin.py").write_text('EXPECTED_KIT_SHA256 = "' + "0" * 64 + '"\n', encoding="utf-8")
        self.assertEqual(run("contract", "check", "--repo", str(self.repo))[0], 1)
        (self.kit.parent / "contract_pin.py").unlink()
        code, out = run("contract", "check", "--repo", str(self.repo))
        self.assertEqual(code, 1)
        self.assertIn("contract_pin.py", out)

    def test_check_detects_extra_file(self):
        self._export_with_pin()
        (self.kit / "local_tweak.py").write_text("x = 1\n", encoding="utf-8")
        code, out = run("contract", "check", "--repo", str(self.repo))
        self.assertEqual(code, 1)
        self.assertIn("local_tweak.py", out)

    def test_repo_without_kit(self):
        self.repo.mkdir(parents=True)
        self.assertEqual(run("contract", "check", "--repo", str(self.repo))[0], 1)

    def test_export_refuses_other_folder_names(self):
        code, out = run("contract", "export", "--to", str(self.repo / "demo_json"))
        self.assertEqual(code, 2)
        self.assertIn("must be named 'contract'", out)


class ValidateCliTest(unittest.TestCase):
    def test_validate_files_and_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name, card in all_cards().items():
                (folder / f"{name}.card.json").write_text(card_check.json_text(card), encoding="utf-8")
            code, out = run("validate", str(folder))
            self.assertEqual(code, 0, out)
            self.assertEqual(out.count("OK"), 3)
            bad = all_cards()["ifc"]
            bad["subjects"][0]["claims"][0]["confidence"] = "certain"
            (folder / "bad.card.json").write_text(card_check.json_text(bad), encoding="utf-8")
            code, out = run("validate", str(folder))
            self.assertEqual(code, 1)
            self.assertIn("bad.card.json", out)

    def test_validate_nothing_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run("validate", tmp)[0], 1)


if __name__ == "__main__":
    unittest.main()
