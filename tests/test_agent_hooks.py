# SPDX-License-Identifier: Apache-2.0
"""Tests for the four vendor-neutral lifecycle hooks (direct API, CLI flags, and stdin JSON)."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from card_examples import all_cards
from aec_orchestrator.agent_kit.hooks import (
    card_and_contract_check,
    safety_and_privacy_guard,
    session_briefing,
    workspace_consistency_check,
)
from aec_orchestrator.agent_kit.hooks._common import (
    EXIT_ALLOW,
    EXIT_ASK,
    EXIT_DENY,
    is_loopback_url,
)
from aec_orchestrator.contract import card_check


def _run_hook(main_fn, argv: list[str], stdin_data: dict | None = None) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    fake_in = io.StringIO(json.dumps(stdin_data) if stdin_data is not None else "")
    fake_in.isatty = lambda: stdin_data is None  # type: ignore[attr-defined]
    with patch("sys.stdin", fake_in), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main_fn(argv)
    return code, out.getvalue() + err.getvalue()


class NeutralHooksTest(unittest.TestCase):
    def test_loopback_url_validator(self):
        for good in ("http://127.0.0.1:1234/v1", "http://localhost:11434/v1", "http://[::1]:8080/v1"):
            ok, _ = is_loopback_url(good)
            self.assertTrue(ok, good)
        for bad in (
            "",
            "https://api.example.invalid/v1",
            "ftp://127.0.0.1/v1",
            "http://user:pass@127.0.0.1:1234/v1",
            "http://192.0.2.10:1234/v1",
        ):
            ok, _ = is_loopback_url(bad)
            self.assertFalse(ok, bad)

    def test_all_hook_self_tests_pass(self):
        for mod in (
            session_briefing,
            safety_and_privacy_guard,
            card_and_contract_check,
            workspace_consistency_check,
        ):
            code, out = _run_hook(mod.main, ["--self-test"])
            self.assertEqual(code, 0, out)
            self.assertIn("OK ", out)

    def test_pre_action_stdin_json_protocol(self):
        code, out = _run_hook(
            safety_and_privacy_guard.main,
            [],
            stdin_data={"event": "pre_action", "action": "http_request", "url": "https://remote.invalid/v1"},
        )
        self.assertEqual(code, EXIT_DENY)
        data = json.loads(out)
        self.assertEqual(data["decision"], "deny")
        self.assertEqual(data["rule_id"], "HAP-LLM-LOOPBACK")

        code_ok, out_ok = _run_hook(
            safety_and_privacy_guard.main,
            [],
            stdin_data={"event": "pre_action", "action": "run_command", "command": "cde-json profiles"},
        )
        self.assertEqual(code_ok, EXIT_ALLOW)
        self.assertEqual(json.loads(out_ok)["decision"], "allow")

        code_ask, out_ask = _run_hook(
            safety_and_privacy_guard.main,
            [],
            stdin_data={"event": "pre_action", "action": "run_command", "command": "rm -rf vectorpdf_history"},
        )
        self.assertEqual(code_ask, EXIT_ASK)
        self.assertEqual(json.loads(out_ask)["rule_id"], "HAP-DESTRUCTIVE-CMD")

    def test_pre_action_blocks_privacy_leaks_and_generated_files(self):
        fake_email = "person" + "@" + "example.invalid"
        r_email = safety_and_privacy_guard.evaluate_pre_action(
            {"action": "write_file", "path": "cde_out/proj.card.json", "content": json.dumps({"note": fake_email})}
        )
        self.assertEqual(r_email["decision"], "deny")
        self.assertEqual(r_email["rule_id"], "HAP-PRIVACY-CARD")

        r_path = safety_and_privacy_guard.evaluate_pre_action(
            {
                "action": "write_file",
                "path": "ifc_out/model.card.json",
                "content": json.dumps({"note": "/Users/username/project/file.ifc"}),
            }
        )
        self.assertEqual(r_path["decision"], "deny")
        self.assertEqual(r_path["rule_id"], "HAP-PRIVACY-CARD")

        r_gen = safety_and_privacy_guard.evaluate_pre_action(
            {"action": "edit_file", "path": "/path/to/proj/_orchestrator/_status.md"}
        )
        self.assertEqual(r_gen["decision"], "deny")
        self.assertEqual(r_gen["rule_id"], "HAP-GENERATED-FILE")

        r_kit = safety_and_privacy_guard.evaluate_pre_action(
            {"action": "write_file", "path": "haparchida-cde-json/cde_json/contract/card_check.py"}
        )
        self.assertEqual(r_kit["decision"], "deny")
        self.assertEqual(r_kit["rule_id"], "HAP-CONVERTER-KIT")

    def test_post_action_validates_valid_and_invalid_cards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, card in all_cards().items():
                (root / f"{name}.card.json").write_text(card_check.json_text(card), encoding="utf-8")
            res_ok = card_and_contract_check.evaluate_post_action(root)
            self.assertEqual(res_ok["decision"], "allow")
            self.assertEqual(res_ok["cards_checked"], 3)

            (root / "bad.card.json").write_text('{"schema": "haparchida.card/1"}', encoding="utf-8")
            res_bad = card_and_contract_check.evaluate_post_action(root)
            self.assertEqual(res_bad["decision"], "deny")
            self.assertEqual(res_bad["cards_checked"], 4)

    def test_session_start_and_stop_on_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            (proj / "_orchestrator").mkdir()
            # an answered question stays written in _status.md; the hooks read the questions, not the text
            (proj / "_orchestrator" / "_status.md").write_text("Conflict Q-a1b2c3d4 pending.\n", encoding="utf-8")
            cde = {"schema": "cde.project/1", "project_id": "PRJ01", "containers": [], "discrepancies": [
                {"discrepancy_id": "d1", "container_id": "PRJ01-X", "field_name": "sha256", "cde_value": "a", "other_value": "b"}]}
            (proj / "cde_out").mkdir()
            (proj / "cde_out" / "prj01.cde.json").write_text(json.dumps(cde), encoding="utf-8")

            start_res = session_briefing.evaluate_session_start(proj)
            self.assertEqual(start_res["decision"], "allow")
            open_ids = start_res["workspace"]["open_questions"]
            self.assertEqual(len(open_ids), 1)
            self.assertNotIn("Q-a1b2c3d4", open_ids)

            stop_res = workspace_consistency_check.evaluate_session_stop(proj)
            self.assertEqual(stop_res["decision"], "allow")
            self.assertEqual(stop_res["open_questions"], open_ids)
            self.assertEqual(len(stop_res["warnings"]), 1)


if __name__ == "__main__":
    unittest.main()
