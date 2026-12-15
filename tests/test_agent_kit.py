# SPDX-License-Identifier: Apache-2.0
"""Tests for the public LLM-neutral agent kit: schema, portability, stdlib-only, and MCP bundle."""

from __future__ import annotations

import ast
import copy
import sys
import unittest
from pathlib import Path
from unittest import mock

from aec_orchestrator import agent_tools
from aec_orchestrator.agent_kit import AGENT_KIT_DIR

try:
    import jsonschema
except ImportError:
    jsonschema = None

REPO_ROOT = Path(__file__).resolve().parent.parent


class AgentKitIntegrityTest(unittest.TestCase):
    def test_validate_agent_kit_passes(self):
        problems = agent_tools.validate_agent_kit(AGENT_KIT_DIR)
        self.assertEqual(problems, [])

    def test_default_settings_valid_and_complete(self):
        settings = agent_tools.load_default_settings()
        self.assertEqual(agent_tools.validate_settings_dict(settings), [])
        self.assertEqual(settings["default_language"], "en")
        self.assertFalse(settings["local_llm"]["enabled"])
        self.assertTrue(settings["local_llm"]["loopback_only"])
        self.assertTrue(settings["local_llm"]["proposals_only"])
        self.assertEqual(settings["local_llm"]["temperature"], 0)
        self.assertEqual(
            set(settings["series"]),
            {"cde-json", "ifc-json", "vectorpdf-json", "pdf-markdown", "outlook-markdown", "aec-orchestrator"},
        )
        outlook = settings["series"]["outlook-markdown"]
        self.assertEqual(outlook["invocation"], "manual")
        self.assertTrue(outlook["optional_external"])
        self.assertEqual(outlook["license"], "MIT")
        self.assertFalse(outlook["mcp"]["supported"])
        self.assertTrue(settings["series"]["pdf-markdown"]["optional_external"])
        self.assertEqual(settings["series"]["pdf-markdown"]["license"], "AGPL-3.0-only")
        self.assertFalse(settings["series"]["pdf-markdown"]["mcp"]["default_enabled"])

    @unittest.skipIf(jsonschema is None, "jsonschema not installed")
    def test_settings_schema_agrees_with_jsonschema(self):
        schema = agent_tools.load_settings_schema()
        settings = agent_tools.load_default_settings()
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.Draft202012Validator(schema).validate(settings)

        bad = copy.deepcopy(settings)
        bad["local_llm"]["loopback_only"] = False
        self.assertTrue(agent_tools.validate_settings_dict(bad))
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.Draft202012Validator(schema).validate(bad)

        bad_lang = copy.deepcopy(settings)
        bad_lang["default_language"] = "de"
        self.assertTrue(agent_tools.validate_settings_dict(bad_lang))
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.Draft202012Validator(schema).validate(bad_lang)

    def test_root_agents_md_exists_and_is_neutral(self):
        agents_md = REPO_ROOT / "AGENTS.md"
        self.assertTrue(agents_md.is_file())
        text = agents_md.read_text(encoding="utf-8")
        for repo in (
            "haparchida-cde-json",
            "haparchida-ifc-json",
            "haparchida-vectorpdf-json",
            "haparchida-pdf-markdown",
            "haparchida-aec-orchestrator",
        ):
            self.assertIn(repo, text)
        for marker in agent_tools.VENDOR_LOCKIN_MARKERS:
            self.assertNotIn(marker, text)

    def test_mcp_config_rendering_defaults_and_opt_ins(self):
        default_cfg = agent_tools.render_mcp_config("/path/to/project")
        servers = default_cfg["mcpServers"]
        self.assertEqual(set(servers), {"haparchida-cde-json", "haparchida-vectorpdf-json", "haparchida-aec-orchestrator"})
        self.assertIn("/path/to/project/cde_out", servers["haparchida-cde-json"]["args"])

        with_pdf = agent_tools.render_mcp_config("/path/to/project", include_pdf_markdown=True)
        self.assertIn("haparchida-pdf-markdown", with_pdf["mcpServers"])
        self.assertIn("haparchida-aec-orchestrator", with_pdf["mcpServers"])
        self.assertEqual(
            servers["haparchida-aec-orchestrator"]["args"], ["mcp", "--project", "/path/to/project"]
        )

    def test_agent_kit_python_uses_stdlib_only(self):
        allowed = set(sys.stdlib_module_names) | {"aec_orchestrator"}
        py_files = list(AGENT_KIT_DIR.rglob("*.py")) + [REPO_ROOT / "aec_orchestrator" / "agent_tools.py"]
        self.assertGreaterEqual(len(py_files), 6)
        for py in py_files:
            tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertIn(top, allowed, f"non-stdlib import {top!r} in {py}")
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    top = node.module.split(".")[0]
                    self.assertIn(top, allowed, f"non-stdlib import {top!r} in {py}")


class CommandSplitTest(unittest.TestCase):
    """Commands from the settings or HAPARCHIDA_*_CMD variables, on both platforms."""

    def test_posix_split(self):
        with mock.patch.object(agent_tools.os, "name", "posix"):
            self.assertEqual(agent_tools.split_command("python3 -m pdf_markdown"), ["python3", "-m", "pdf_markdown"])
            self.assertEqual(agent_tools.split_command("'/opt/my tools/cde-json'"), ["/opt/my tools/cde-json"])

    def test_windows_paths_keep_their_backslashes(self):
        with mock.patch.object(agent_tools.os, "name", "nt"):
            self.assertEqual(agent_tools.split_command(r"D:\exports\tools\cde-json.exe"), [r"D:\exports\tools\cde-json.exe"])
            self.assertEqual(agent_tools.split_command(r'"D:\exports\my tools\ifc-json.exe" --help'),
                             [r"D:\exports\my tools\ifc-json.exe", "--help"])

    def test_unbalanced_quotes_do_not_crash(self):
        with mock.patch.object(agent_tools.os, "name", "posix"):
            self.assertEqual(agent_tools.split_command('cde-json "broken'), ["cde-json", '"broken'])

    def test_manual_tools_are_not_split_or_probed(self):
        settings = {"series": {"outlook-markdown": {"cli": "a macro's name (run by the user)", "invocation": "manual"}}}
        result = agent_tools.probe_series_tools(settings)["outlook-markdown"]
        self.assertTrue(result["manual"])
        self.assertFalse(result["available"])


if __name__ == "__main__":
    unittest.main()
