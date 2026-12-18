# SPDX-License-Identifier: Apache-2.0
"""The inspector MCP server, through the SDK's in-memory client (skipped without the extra `mcp>=2.3`)."""

from __future__ import annotations

import json
import os
import unittest
from unittest import mock

try:
    import anyio
    from mcp.client import Client
    from mcp.client.extension import advertise
    from mcp.server.apps import APP_MIME_TYPE, EXTENSION_ID
    from mcp_types import ElicitResult

    from aec_orchestrator.mcp_server import __version__, build_server

    HAVE_MCP = True
except ImportError:  # the optional extra is not installed
    HAVE_MCP = False

from aec_orchestrator.sync import run_sync
from monitor_fixtures import TempWorkspace, stub_command
from sync_fixtures import GR, SyncWorkspace

EXPECTED_TOOLS = [
    "show_dashboard",
    "dashboard_record_decision",
    "get_status",
    "list_open_questions",
    "get_question",
    "list_decisions",
    "list_outputs",
    "read_output",
    "get_history",
    "list_runs",
    "get_run",
    "get_entity",
    "find_entities",
    "trace_artifact",
    "get_claims",
    "query_issues",
    "query_validations",
    "get_decision_graph",
    "search_claims",
    "record_decision",
    "run_converter",
]


@unittest.skipUnless(HAVE_MCP, "needs the optional extra: pip install -e '.[mcp]'")
class InspectorServerTest(unittest.TestCase):
    def run_client(self, root, body, *, answer="accept", apps=True, ask=True):
        asked: list[str] = []

        async def on_elicit(ctx, params):
            asked.append(params.message)
            return ElicitResult(action=answer, content={"confirm": True} if answer == "accept" else None)

        async def main():
            kwargs = {}
            if ask:
                kwargs["elicitation_callback"] = on_elicit
            if apps:
                kwargs["extensions"] = [advertise(EXTENSION_ID, {"mimeTypes": [APP_MIME_TYPE]})]
            async with Client(build_server(root), **kwargs) as client:
                return await body(client)

        return anyio.run(main), asked

    def test_registry_tools(self):
        async def body(c):
            out = {}
            out["none"] = await c.call_tool("find_entities", {})
            run_sync(c._hap_root)
            out["entity"] = await c.call_tool("get_entity", {"key": f"container:{GR}"})
            out["conflicts"] = await c.call_tool("find_entities", {"state": "conflict"})
            out["trace"] = await c.call_tool("trace_artifact", {"query": f"{GR}_RevC.pdf"})
            out["claims"] = await c.call_tool("get_claims", {"entity": "space:01/1.04", "key": "space.area_m2"})
            return out

        with SyncWorkspace() as root:
            async def wrapped(c):
                c._hap_root = root
                return await body(c)

            out, _ = self.run_client(root, wrapped)
        self.assertTrue(out["none"].is_error)
        entity = out["entity"].structured_content["entity"]
        self.assertEqual(entity["resolved"]["status"]["state"], "conflict")
        self.assertNotIn("claims", entity)
        keys = [e["key"] for e in out["conflicts"].structured_content["entities"]]
        self.assertEqual(keys, [f"container:{GR}", "space:01/1.04"])
        trace = out["trace"].structured_content["matches"][0]
        self.assertEqual([(lk["entity"], lk["tier"]) for lk in trace["links"]], [(f"container:{GR}", "T1")])
        self.assertIn("space:01/1.04", trace["used_by"])
        claims = out["claims"].structured_content["claims"]
        self.assertEqual(sorted(c["value"] for c in claims), [21.2, 24.1])
        self.assertTrue(all(c["source_sha256"] and c["evidence"] for c in claims))

    def test_discovery_order_app_and_resources(self):
        async def body(c):
            tools = (await c.list_tools()).tools
            ui = await c.read_resource("ui://haparchida/dashboard.html")
            res = [str(r.uri) for r in (await c.list_resources()).resources]
            templates = [t.uri_template for t in (await c.list_resource_templates()).resource_templates]
            prompts = [p.name for p in (await c.list_prompts()).prompts]
            dash = await c.call_tool("show_dashboard", {})
            return (c.protocol_version, c.server_info.version), tools, ui, res, templates, prompts, dash

        with TempWorkspace() as root:
            (version, tools, ui, res, templates, prompts, dash), _ = self.run_client(root, body)
        self.assertEqual(version, ("2026-07-28", __version__))
        self.assertEqual([t.name for t in tools], EXPECTED_TOOLS)
        self.assertTrue(all(t.output_schema for t in tools))
        meta = {t.name: (t.meta or {}).get("ui") for t in tools}
        self.assertEqual(meta["show_dashboard"], {"resourceUri": "ui://haparchida/dashboard.html"})
        self.assertEqual(meta["dashboard_record_decision"]["visibility"], ["app"])
        self.assertEqual(ui.contents[0].mime_type, APP_MIME_TYPE)
        self.assertIn("haparchida://status", res)
        self.assertEqual(templates, ["haparchida://series/{tool}/summary", "haparchida://series/{tool}/file/{+path}"])
        self.assertIn("orchestrator-monitor", prompts)
        self.assertEqual(dash.structured_content["schema"], "haparchida.monitor/1")
        self.assertTrue(dash.structured_content["app"])

    def test_record_decision_needs_confirmation(self):
        async def body(c):
            args = {"include_answered": True}
            qs = (await c.call_tool("list_open_questions", args)).structured_content["questions"]
            q = next(q for q in qs if q["kind"] == "vectorpdf_revision_mismatch")
            r = await c.call_tool("record_decision", {"question_id": q["id"], "value": "B", "note": "checked",
                                                        "actor_role": "lead_appointed_party", "rationale_code": "site_check"})
            return q, r.structured_content

        with TempWorkspace() as root:
            (q, ok), asked = self.run_client(root, body)
            self.assertTrue(ok["recorded"], ok)
            for shown in (q["id"], "checked", "lead_appointed_party", "site_check"):  # everything that will be written
                self.assertIn(shown, asked[0])
            (_, declined), _ = self.run_client(root, body, answer="decline")
            self.assertFalse(declined["recorded"])
            (_, no_host), asked = self.run_client(root, body, ask=False, apps=False)
            self.assertEqual(asked, [])
            self.assertFalse(no_host["recorded"])
            self.assertIn("decide --project .", no_host["command"])
            lines = (root / "_orchestrator" / "decisions.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0])["via"], "mcp")

    def test_dashboard_click_is_app_only(self):
        async def body(c):
            qs = (await c.call_tool("list_open_questions", {})).structured_content["questions"]
            r = await c.call_tool("dashboard_record_decision", {"question_id": qs[0]["id"], "dismiss": True})
            return r.structured_content

        with TempWorkspace() as root:
            ok, _ = self.run_client(root, body)
            self.assertTrue(ok["recorded"])
            self.assertEqual(ok["snapshot"]["question_counts"]["dismissed"], 1)
            refused, _ = self.run_client(root, body, apps=False)
        self.assertFalse(refused["recorded"])

    def test_reads_stay_in_the_project(self):
        async def body(c):
            files = (await c.call_tool("list_outputs", {"tool": "cde-json"})).structured_content["files"]
            text = await c.read_resource("haparchida://series/cde-json/file/cde_out/prj01.cde.json")
            out = await c.call_tool("read_output", {"path": "../escape.json"})
            try:
                await c.read_resource("haparchida://series/cde-json/file/../../escape.json")
                traversal = "read"
            except Exception:  # noqa: BLE001 - any refusal is fine
                traversal = "refused"
            outlook = await c.call_tool("run_converter", {"tool": "outlook-markdown", "inputs": ["raw/mail"]})
            return files, text, out, traversal, outlook.structured_content

        with TempWorkspace() as root:
            (files, text, out, traversal, outlook), _ = self.run_client(root, body)
        self.assertIn("cde_out/prj01.cde.json", files)
        self.assertIn("cde.project/1", text.contents[0].text)
        self.assertTrue(out.is_error)
        self.assertEqual(traversal, "refused")
        self.assertFalse(outlook["started"])
        self.assertIn("run it yourself", outlook["message"])

    def test_confirmed_run_returns_a_handle(self):
        async def body(c):
            r = await c.call_tool("run_converter", {"tool": "ifc-json", "inputs": ["raw/model.ifc"]})
            run_id = r.structured_content["run"]["run_id"]
            for _ in range(100):
                state = (await c.call_tool("get_run", {"run_id": run_id})).structured_content
                if state["run"]["status"] != "running":
                    return r.structured_content, state
                await anyio.sleep(0.05)
            return r.structured_content, state

        with TempWorkspace() as root:
            (root / "raw" / "model.ifc").write_text("ISO-10303-21;", encoding="utf-8")
            with mock.patch.dict(os.environ, {"HAPARCHIDA_IFC_CMD": stub_command(root.parent)}):
                (started, state), asked = self.run_client(root, body)
        self.assertTrue(started["started"])
        self.assertIn("--output ifc_out", asked[0])
        self.assertEqual(state["run"]["status"], "finished")
        self.assertEqual(state["run"]["exit_code"], 0)


if __name__ == "__main__":
    unittest.main()
