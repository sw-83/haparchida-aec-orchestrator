# SPDX-License-Identifier: Apache-2.0
"""CLI tests for `haparchida-aec-orchestrator agent <status|validate|init|mcp-config|hook>`."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aec_orchestrator.cli import main


def run(*argv: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    fake_in = io.StringIO("")
    fake_in.isatty = lambda: True  # type: ignore[attr-defined]
    with patch("sys.stdin", fake_in), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue() + err.getvalue()


class AgentCliTest(unittest.TestCase):
    def test_agent_status_json_and_text(self):
        code, out = run("agent", "status", "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data["agent_kit_ok"])
        self.assertTrue(data["canonical_kit_ok"])
        self.assertEqual(data["counts"]["agents"], 8)
        self.assertEqual(data["counts"]["skills"], 7)
        self.assertEqual(data["counts"]["workflows"], 6)
        self.assertEqual(data["counts"]["hooks"], 4)

        code_txt, out_txt = run("agent", "status")
        self.assertEqual(code_txt, 0, out_txt)
        self.assertIn("Agent kit: OK", out_txt)

    def test_agent_validate_bundled_kit(self):
        code, out = run("agent", "validate")
        self.assertEqual(code, 0, out)
        self.assertIn("OK", out)

    def test_agent_init_and_validate_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "sample_project"
            code, out = run("agent", "init", "--to", str(proj))
            self.assertEqual(code, 0, out)
            self.assertTrue((proj / "_orchestrator" / "agent_settings.json").is_file())
            self.assertTrue((proj / "_orchestrator" / "mcp.json").is_file())
            self.assertTrue((proj / "AGENTS.md").is_file())

            # Refuses overwrite without --force
            code_dup, out_dup = run("agent", "init", "--to", str(proj))
            self.assertEqual(code_dup, 2)
            self.assertIn("--force", out_dup)

            # Overwrite with --force and --include-pdf-markdown succeeds
            code_f, out_f = run("agent", "init", "--to", str(proj), "--include-pdf-markdown", "--force")
            self.assertEqual(code_f, 0, out_f)
            mcp_data = json.loads((proj / "_orchestrator" / "mcp.json").read_text(encoding="utf-8"))
            self.assertIn("haparchida-pdf-markdown", mcp_data["mcpServers"])

            # Validate scaffolded project settings
            code_v, out_v = run("agent", "validate", str(proj / "_orchestrator" / "agent_settings.json"))
            self.assertEqual(code_v, 0, out_v)

            # Status against initialized project
            code_s, out_s = run("agent", "status", "--project", str(proj), "--json")
            self.assertEqual(code_s, 0, out_s)
            status = json.loads(out_s)
            self.assertTrue(status["project"]["initialized"])
            self.assertTrue(status["project"]["has_agents_md"])
            self.assertTrue(status["project"]["has_mcp_json"])

    def test_agent_mcp_config_flags(self):
        code, out = run("agent", "mcp-config", "--project", "/path/to/proj")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(
            set(data["mcpServers"]), {"haparchida-cde-json", "haparchida-vectorpdf-json", "haparchida-aec-orchestrator"}
        )
        self.assertEqual(data["mcpServers"]["haparchida-aec-orchestrator"]["args"], ["mcp", "--project", "/path/to/proj"])

        code2, out2 = run("agent", "mcp-config", "--project", "/path/to/proj", "--include-pdf-markdown", "--include-planned")
        self.assertEqual(code2, 0, out2)
        data2 = json.loads(out2)
        self.assertEqual(
            set(data2["mcpServers"]),
            {
                "haparchida-cde-json",
                "haparchida-vectorpdf-json",
                "haparchida-pdf-markdown",
                "haparchida-aec-orchestrator",
            },
        )

    def test_agent_hook_cli_dispatch(self):
        code_ok, out_ok = run("agent", "hook", "pre-action", "--url", "http://127.0.0.1:1234/v1")
        self.assertEqual(code_ok, 0, out_ok)
        self.assertEqual(json.loads(out_ok)["decision"], "allow")

        code_deny, out_deny = run("agent", "hook", "pre-action", "--url", "https://api.example.invalid/v1")
        self.assertEqual(code_deny, 2, out_deny)
        self.assertEqual(json.loads(out_deny)["rule_id"], "HAP-LLM-LOOPBACK")

        code_st, out_st = run("agent", "hook", "session-start", "--self-test")
        self.assertEqual(code_st, 0, out_st)


if __name__ == "__main__":
    unittest.main()
