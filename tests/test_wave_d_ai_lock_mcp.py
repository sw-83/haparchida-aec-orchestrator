# SPDX-License-Identifier: Apache-2.0
"""Tests: loopback LLM client, deterministic verifier, proposals cache, decision graph, lock, 3-layer MCP, 8 agents."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from aec_orchestrator import agent_tools
from aec_orchestrator.adjudicate import load_proposals, verify_proposal
from aec_orchestrator.bench import build_golden_workspace
from aec_orchestrator.llm import LocalLlmClient, require_loopback
from aec_orchestrator.mcp_contract import AecQueryContract
from aec_orchestrator.monitor import Workspace, build_snapshot, record_decision
from aec_orchestrator.monitor.dashboard import render_file
from aec_orchestrator.sync import run_sync
from aec_orchestrator.sync.decision_graph import load_decision_graph


class TestWaveDAiLockMcp(unittest.TestCase):
    def test_loopback_only_enforcement(self) -> None:
        self.assertEqual(require_loopback("http://127.0.0.1:1234/v1"), "http://127.0.0.1:1234/v1")
        self.assertEqual(require_loopback("http://localhost:11434/v1/"), "http://localhost:11434/v1")
        self.assertEqual(require_loopback("http://[::1]:8000/v1"), "http://[::1]:8000/v1")
        for bad in ("https://api.openai.com/v1", "https://example.invalid:1234/v1", "ftp://127.0.0.1/v1"):
            with self.assertRaises(ValueError):
                require_loopback(bad)
            with self.assertRaises(ValueError):
                LocalLlmClient(backend="lmstudio", base_url=bad)

    def test_deterministic_verifier_rules(self) -> None:
        task_ok = {
            "task": "map_level_label",
            "target": "storey:gid:abc",
            "candidates": ["00", "01", "02", "RF"],
            "context_text": "Storey key=storey:gid:abc name='Dachgeschoss' elevation_m=6.4",
            "elevation_m": 6.4,
            "question_kind": "ambiguous_level",
        }
        v_pass = verify_proposal(
            task_ok,
            {
                "proposed_value": "02",
                "evidence_quote": "name='Dachgeschoss' elevation_m=6.4",
                "rationale": "Elevation 6.4 indicates upper floor 02.",
            },
        )
        self.assertEqual(v_pass["state"], "proposed_verified")
        self.assertTrue(v_pass["all_checks_passed"])

        # Hallucinated number -> proposed_pending (not verified!)
        v_halluc = verify_proposal(
            task_ok,
            {
                "proposed_value": "02",
                "evidence_quote": "elevation_m=6.4",
                "rationale": "Ceiling height is 42.5 m which matches floor 02.",
            },
        )
        self.assertEqual(v_halluc["state"], "proposed_pending")
        self.assertFalse(v_halluc["checks"]["numbers_grounded"])

        # Hard refusal on observed conflict
        task_conflict = {**task_ok, "question_kind": "registry_conflict"}
        v_refused = verify_proposal(
            task_conflict,
            {"proposed_value": "02", "evidence_quote": "elevation_m=6.4", "rationale": "Pick 02."},
        )
        self.assertEqual(v_refused["state"], "rejected")
        self.assertFalse(v_refused["checks"]["no_contradiction"])

    def test_sync_with_local_ai_cache_decision_graph_and_layer2_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws_root = Path(tmp) / "gld"
            build_golden_workspace(ws_root)

            call_count = 0

            def mock_llm(_sys: str, user: dict) -> dict:
                nonlocal call_count
                call_count += 1
                ctx = user["context_text"]
                cands = user["candidates"]
                quote = ctx.splitlines()[0][:40]
                val = "02" if "02" in cands else cands[0]
                return {
                    "model": "mock-gpt-oss-20b",
                    "response": {
                        "proposed_value": val,
                        "evidence_quote": quote,
                        "rationale": "Matched candidate directly from context.",
                    },
                }

            res1 = run_sync(
                ws_root,
                generated_at="2026-11-18T12:00:00Z",
                llm="lmstudio",
                llm_call=mock_llm,
                llm_model="mock-gpt-oss-20b",
            )
            self.assertEqual(res1["llm"], "lmstudio")
            self.assertGreater(call_count, 0)
            self.assertGreater(res1["adjudication"]["proposals_appended"], 0)
            first_calls = call_count

            # Second sync MUST hit (input_sha256, model) cache -> 0 new LLM calls!
            res2 = run_sync(
                ws_root,
                generated_at="2026-11-18T12:00:00Z",
                llm="lmstudio",
                llm_call=mock_llm,
                llm_model="mock-gpt-oss-20b",
            )
            self.assertEqual(call_count, first_calls)
            self.assertEqual(res2["adjudication"]["proposals_appended"], 0)

            ws = Workspace.open(ws_root)
            props = load_proposals(ws)
            self.assertTrue(props)
            self.assertEqual(props[0]["data_sovereignty_tier"], "local_loopback")
            self.assertTrue(props[0]["human_oversight_required"])
            self.assertTrue(props[0]["prompt_hash"])

            # Record 2 human decisions on the same open question to verify supersession chain
            snap = build_snapshot(ws)
            q0 = snap["questions"][0]
            record_decision(
                ws, q0, value="C02", actor_role="lead_appointed_party", rationale_code="cde_authoritative", at="2026-11-18T12:05:00Z"
            )
            record_decision(
                ws, q0, value="C01", actor_role="appointing_party", rationale_code="approved_correction", at="2026-11-18T12:10:00Z"
            )
            run_sync(ws_root, generated_at="2026-11-18T12:15:00Z", llm="off")

            dg = load_decision_graph(ws)
            self.assertIsNotNone(dg)
            self.assertGreater(dg["summary"]["ai_proposals"], 0)
            self.assertGreaterEqual(dg["summary"]["human_decisions"], 2)
            self.assertTrue(any(e["rel"] == "supersedes" for e in dg["edges"]))

            # Verify Layer 2 AecQueryContract (4 new iterative agentic queries)
            contract = AecQueryContract(ws_root)
            issues = contract.query_issues(status="Open")
            self.assertEqual(issues["count"], 1)
            self.assertEqual(issues["issues"][0]["guid"], "bcf-gld01-fire-001")

            vals_fail = contract.query_validations(status="fail")
            self.assertEqual(vals_fail["count"], 2)
            vals_ids = contract.query_validations(standard="ids")
            self.assertEqual(vals_ids["count"], 2)

            filtered_dg = contract.get_decision_graph(question_id=q0["id"])
            self.assertGreaterEqual(len(filtered_dg["nodes"]), 2)

            claims = contract.search_claims(key="geo.crs_epsg")
            self.assertEqual(claims["count"], 2)

            # Verify offline dashboard renders AI oversight & semantic verification sections
            snap_after = build_snapshot(ws)
            self.assertGreater(snap_after["ai_oversight"]["proposals_total"], 0)
            self.assertEqual(snap_after["semantic_verification"]["issues"], 1)
            self.assertEqual(snap_after["semantic_verification"]["validations_failed"], 2)
            html = render_file(snap_after)
            self.assertIn("AI proposals and human decisions", html)

    def test_eight_stakeholder_agents_registered_and_valid(self) -> None:
        settings = agent_tools.load_default_settings()
        self.assertEqual(len(settings["agents"]), 8)
        self.assertEqual(agent_tools.validate_agent_kit(), [])


if __name__ == "__main__":
    unittest.main()
