# SPDX-License-Identifier: Apache-2.0
"""Tests: validation reports (IDS/LOIN/SHACL), BCF issues, ISO 21597 ICDD & BOT JSON-LD export, Golden Benchmark."""

from __future__ import annotations

import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from aec_orchestrator.bench import build_golden_workspace, run_benchmark
from aec_orchestrator.contract import card_check
from aec_orchestrator.export import export_project
from aec_orchestrator.monitor.collect import Workspace
from aec_orchestrator.sync import load_registry, run_sync


class TestWaveCSemanticsExportBench(unittest.TestCase):
    def test_context_example_matches_schema(self) -> None:
        example_path = Path(__file__).resolve().parents[1] / "docs" / "examples" / "registry_context_example.json"
        self.assertTrue(example_path.is_file())
        data = json.loads(example_path.read_text(encoding="utf-8"))
        self.assertEqual(card_check.validate_context(data), [])

    def test_validation_xml_ids_and_loin_adapter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws_root = Path(tmp)
            val_dir = ws_root / "validation_out"
            val_dir.mkdir(parents=True)
            (val_dir / "model_checks.ids.xml").write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<ids containerId="PRJ01-ARC-B1-ZZ-M3-A-0001">'
                '<specifications>'
                '<specification identifier="IDS-001" status="pass"/>'
                '<specification identifier="IDS-002" status="fail"/>'
                '</specifications>'
                '</ids>\n',
                encoding="utf-8",
            )
            run_sync(ws_root, generated_at="2026-11-18T12:00:00Z")
            reg = load_registry(Workspace.open(ws_root))
            v_ents = [e for e in reg["entities"] if e["type"] == "validation_check"]
            self.assertEqual(len(v_ents), 2)
            v_qs = [q for q in reg["open_questions"] if q["kind"] == "validation_failure"]
            self.assertEqual(len(v_qs), 1)
            self.assertIn("IDS-002", v_qs[0]["title"])

    def test_icdd_and_bot_jsonld_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws_root = root / "ws"
            build_golden_workspace(ws_root)
            run_sync(ws_root, generated_at="2026-11-18T12:00:00Z")

            icdd_path = root / "export" / "gld01.icdd"
            res_icdd = export_project(ws_root, fmt="icdd", out_path=icdd_path)
            self.assertEqual(res_icdd["format"], "icdd")
            self.assertTrue(icdd_path.is_file())
            with zipfile.ZipFile(icdd_path, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("index.rdf", names)
                self.assertIn("Payload triples/links.rdf", names)
                ET.fromstring(zf.read("index.rdf"))
                links_root = ET.fromstring(zf.read("Payload triples/links.rdf"))
                self.assertTrue(any("DirectedBinaryLink" in el.tag for el in links_root.iter()))

            jsonld_path = root / "export" / "gld01.jsonld"
            res_jld = export_project(ws_root, fmt="jsonld", out_path=jsonld_path)
            self.assertEqual(res_jld["format"], "jsonld")
            jld = json.loads(jsonld_path.read_text(encoding="utf-8"))
            self.assertIn("@context", jld)
            self.assertIn("bot", jld["@context"])
            self.assertIn("icdd", jld["@context"])
            types = {t for node in jld["@graph"] for t in node.get("@type", [])}
            self.assertIn("bot:Storey", types)
            self.assertIn("bot:Space", types)
            self.assertIn("hap:BcfIssue", types)
            self.assertIn("hap:ValidationCheck", types)

    def test_golden_benchmark_passes_all_thresholds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "bench_out"
            res = run_benchmark(out_dir=out_dir, llm="off")
            self.assertTrue(res["passed"])
            self.assertEqual(res["metrics"]["link_precision"], 1.0)
            self.assertEqual(res["metrics"]["link_recall"], 1.0)
            self.assertEqual(res["metrics"]["detected_errors"], 10)
            self.assertEqual(res["metrics"]["wrong_fills"], 0)
            self.assertTrue(res["metrics"]["deterministic"])
            self.assertTrue((out_dir / "BENCHMARK_REPORT.md").is_file())
            self.assertTrue((out_dir / "benchmark_results.json").is_file())


if __name__ == "__main__":
    unittest.main()
