# SPDX-License-Identifier: Apache-2.0
"""Tests of `sync`: hub adapters, links, storeys, spaces, reconcile, decisions, registry, events, _status.md."""

from __future__ import annotations

import contextlib
import io
import json
import unittest

from aec_orchestrator.adapters import adapter_cards, is_adapter_card
from aec_orchestrator.cli import main
from aec_orchestrator.contract import card_check
from aec_orchestrator.monitor import Workspace, build_snapshot, record_decision
from aec_orchestrator.monitor.questions import find_question
from aec_orchestrator.sync import run_sync

from monitor_fixtures import TempWorkspace
from sync_fixtures import AM1, DT, GR, M3, RP, SyncWorkspace


def registry(root):
    return json.loads((root / "_orchestrator" / "registry.json").read_text(encoding="utf-8"))


def entity(reg, key):
    return next(e for e in reg["entities"] if e["key"] == key)


def links(reg):
    return {(e["key"], lk["filename"]): (lk["tier"], lk.get("revision")) for e in reg["entities"] for lk in e["links"]}


def question(reg, kind, **match):
    return next(q for q in reg["open_questions"] if q["kind"] == kind and all(q.get(k) == v for k, v in match.items()))


def decide(root, qid, value=None, dismiss=False):
    ws = Workspace.open(root)
    q = find_question(build_snapshot(ws)["questions"], qid)
    record_decision(ws, q, value=value, dismiss=dismiss)


def cli(*args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = main(list(args))
    return code, out.getvalue()


class AdapterTests(unittest.TestCase):
    def test_every_adapter_card_is_valid_and_marked(self):
        with SyncWorkspace() as root:
            cards = adapter_cards(Workspace.open(root))
            schemas = sorted({c["producer"]["schema"] for c, _ in cards})
            self.assertEqual(schemas, ["cde.project/1", "ifc.manifest/1", "outlook_markdown.note/1",
                                       "pdf_markdown.document/1", "vectorpdf.drawing/1"])
            for card, native in cards:
                self.assertEqual(card_check.validate_card(card), [], native)
                self.assertTrue(is_adapter_card(card))
                self.assertEqual(card["producer"]["tool"], "haparchida-aec-orchestrator")
            # the unrelated e-mail note names no container, so it gets no card
            self.assertNotIn("raw/mail/other.md", [n for _, n in cards])

    def test_ifc_space_name_is_a_number_only_when_it_looks_like_one(self):
        with SyncWorkspace() as root:
            ifc = next(c for c, n in adapter_cards(Workspace.open(root)) if n.endswith("00_manifest.json"))
            space = next(s for s in ifc["subjects"] if s["ref"] == "space:SP104")
            values = {c["key"]: c["value"] for c in space["claims"]}
            self.assertEqual(values["space.number"], "1.04")
            self.assertEqual(values["space.name"], "Besprechung")
            self.assertEqual(values["space.area_m2"], 24.1)


class SyncTests(unittest.TestCase):
    def test_links_conflicts_and_idempotence(self):
        with SyncWorkspace() as root:
            first = run_sync(root)
            reg = registry(root)
            self.assertEqual(reg["schema"], "haparchida.registry/1")
            got = links(reg)
            self.assertEqual(got[(f"container:{GR}", f"{GR}_RevC.pdf")], ("T1", "C"))
            copy = next(c for c in reg["cards"] if c["source"]["filename"] == "Copy of plan.pdf")  # E4: renamed, same sha
            self.assertEqual((copy["state"], copy["errors"]), ("duplicate", ["same source (sha256) as vectorpdf_out/GR_RevC.json"]))
            self.assertEqual(got[(f"container:{GR}", f"{GR}_RevB.pdf")], ("T1", "B"))
            self.assertEqual(got[(f"container:{DT}", f"{DT}_RevA.pdf")], ("T2", "A"))
            self.assertEqual(got[(f"container:{M3}", f"{M3}_C01.ifc")], ("T1", "C01"))
            self.assertEqual(got[(f"container:{RP}", f"{RP}_C01.pdf")], ("T1", "C01"))
            self.assertEqual(got[(f"container:{RP}", "linked.md")][0], "T3")

            gr = entity(reg, f"container:{GR}")
            self.assertEqual(gr["resolved"]["status"]["state"], "conflict")  # E1
            self.assertEqual(gr["resolved"]["suitability"]["state"], "conflict")
            self.assertEqual(gr["resolved"]["container_id"]["state"], "agreed")
            self.assertIn(f"revision:{GR}/B", gr["revisions"])
            rev_b = entity(reg, f"revision:{GR}/B")
            self.assertEqual(rev_b["resolved"]["status"], {"claims": rev_b["resolved"]["status"]["claims"],
                                                           "state": "agreed", "value": "shared"})

            room = entity(reg, "space:01/1.04")
            self.assertEqual(room["members"], ["drawing:" + f"{GR}_RevC.pdf#1.04", "ifc:SP104"])
            self.assertEqual(room["resolved"]["space.area_m2"]["state"], "conflict")  # E3
            self.assertEqual(room["resolved"]["space.name"]["state"], "unresolved")  # E9: wording, no question
            self.assertEqual(room["resolved"]["space.number"]["state"], "agreed")
            self.assertEqual(len(reg["unmatched"]["rooms_from_older_revisions"]), 1)
            self.assertEqual(entity(reg, "storey:01")["level_rules"][0]["confidence"], "high")

            kinds = sorted(q["kind"] for q in reg["open_questions"] if q["state"] == "open")
            self.assertEqual(kinds, ["ambiguous_match", "changed_content", "registry_conflict",
                                     "registry_conflict", "registry_conflict"])
            self.assertEqual(question(reg, "changed_content")["source"], f"haparchida-vectorpdf-json:{DT}_RevA.pdf")
            self.assertGreater(first["events_appended"], 0)

            before = (root / "_orchestrator" / "registry.json").read_bytes()
            second = run_sync(root)
            self.assertFalse(second["registry_written"])
            self.assertEqual(second["events_appended"], 0)
            self.assertEqual((root / "_orchestrator" / "registry.json").read_bytes(), before)
            status = (root / "_orchestrator" / "_status.md").read_text(encoding="utf-8")
            for heading in ("## 1. Open questions (5)", "## 4. Unmatched", "## 8. Cards"):
                self.assertIn(heading, status)

    def test_decisions_are_applied(self):
        with SyncWorkspace() as root:
            run_sync(root)
            reg = registry(root)
            area_q = question(reg, "registry_conflict", key="space.area_m2")
            amb_q = question(reg, "ambiguous_match")
            changed_q = question(reg, "changed_content")
            self.assertEqual(sorted(o["value"] for o in area_q["options"] if o["kind"] == "value"), ["21.2", "24.1"])
            decide(root, area_q["id"], "24.1")
            decide(root, amb_q["id"], AM1)
            decide(root, changed_q["id"], "different_document")
            result = run_sync(root)
            reg = registry(root)
            area = entity(reg, "space:01/1.04")["resolved"]["space.area_m2"]
            self.assertEqual((area["state"], area["value"]), ("decided", 24.1))
            got = links(reg)
            self.assertEqual(got[(f"container:{AM1}", "shared_sheet.pdf")][0], "decided")
            self.assertNotIn((f"container:{DT}", f"{DT}_RevA.pdf"), got)
            self.assertEqual(reg["stats"]["questions"], {"decided": 3, "open": 2})
            self.assertEqual(len(result["open_questions"]), 2)
            events = [json.loads(line) for line in (root / "_orchestrator" / "events.jsonl").read_text().splitlines()]
            applied = [e for e in events if e["subtype"] == "decision_applied"]
            self.assertEqual([(e["entity"], e["key"], e["actor"]) for e in applied], [("space:01/1.04", "space.area_m2", "user")])
            self.assertIn("space:01/1.04 space.area_m2 = **24.1**",
                          (root / "_orchestrator" / "_status.md").read_text(encoding="utf-8"))

    def test_storey_rules_disagree_and_decision(self):
        with SyncWorkspace(storey_names=("Untergeschoss", "1. Obergeschoss")) as root:
            run_sync(root)
            reg = registry(root)
            q = question(reg, "storey_level")
            self.assertEqual(sorted(v["value"] for v in q["values"]), ["00", "B1"])
            self.assertIn("storey:gid:S00", [e["key"] for e in reg["entities"]])
            decide(root, q["id"], "00")
            run_sync(root)
            reg = registry(root)
            self.assertEqual(entity(reg, "storey:00")["members"], ["S00"])
            self.assertEqual(entity(reg, "storey:00")["level_rules"][0]["rule"], "decided")

    def test_converter_card_replaces_adapter_card_and_invalid_cards_are_listed(self):
        with SyncWorkspace() as root:
            ws = Workspace.open(root)
            ifc_card = next(c for c, n in adapter_cards(ws) if n.endswith("00_manifest.json"))
            own = json.loads(json.dumps(ifc_card))
            own["producer"] = {"tool": "haparchida-ifc-json", "version": "0.3.0", "schema": "ifc.manifest/1",
                               "generated_at": "2026-12-02T00:00:00Z"}
            own["warnings"] = []
            card_check.finalize_card(own)
            self.assertEqual(card_check.validate_card(own), [])
            (root / "ifc_out" / "model.card.json").write_text(json.dumps(own), encoding="utf-8")
            (root / "ifc_out" / "broken.card.json").write_text('{"schema": "haparchida.card/1"}', encoding="utf-8")
            run_sync(root)
            reg = registry(root)
            states = {(c["producer_kind"], c["converter"], c["state"]) for c in reg["cards"]}
            self.assertIn(("converter", "haparchida-ifc-json", "ok"), states)
            self.assertIn(("hub-adapter", "haparchida-ifc-json", "replaced"), states)
            broken = next(c for c in reg["cards"] if c.get("path") == "ifc_out/broken.card.json")
            self.assertEqual(broken["state"], "invalid")
            self.assertEqual(entity(reg, "space:01/1.04")["resolved"]["space.number"]["state"], "agreed")
            events = (root / "_orchestrator" / "events.jsonl").read_text(encoding="utf-8")
            self.assertIn('"subtype": "card_invalid"', events)


class MonitorOnRegistryTests(unittest.TestCase):
    def test_registry_questions_replace_native_cde_discrepancies(self):
        with TempWorkspace() as root:
            before = {q["kind"] for q in build_snapshot(Workspace.open(root))["questions"]}
            self.assertIn("cde_discrepancy", before)
            run_sync(root)
            snap = build_snapshot(Workspace.open(root))
            kinds = {q["kind"] for q in snap["questions"]}
            self.assertNotIn("cde_discrepancy", kinds)
            self.assertIn("registry_conflict", kinds)
            self.assertTrue(snap["hub"]["registry"])
            self.assertIn("stats", snap["hub"]["registry_info"])
            conflict = next(q for q in snap["questions"] if q["kind"] == "registry_conflict" and q["key"] == "status")
            self.assertEqual(conflict["tool"], "aec-orchestrator")
            self.assertEqual(sorted(v["value"] for v in conflict["values"]), ["published", "shared"])


class SyncCliTests(unittest.TestCase):
    def test_cli(self):
        with SyncWorkspace() as root:
            code, out = cli("sync", str(root), "--llm", "off")
            self.assertEqual(code, 0)
            self.assertIn("5 open question(s) from sync", out)
            code, out = cli("sync", str(root), "--json")
            self.assertEqual((code, json.loads(out)["events_appended"]), (0, 0))
            self.assertEqual(cli("sync", str(root), "--fail-on-conflicts")[0], 3)
            from unittest.mock import patch
            task = {"task": "infer_discipline", "target": "container:X", "candidates": ["architecture"],
                    "context_text": "X", "input_sha256": "0" * 64, "question_kind": "missing_discipline"}
            with patch(
                "aec_orchestrator.adjudicate.runner.LocalLlmClient.discover_model",
                side_effect=RuntimeError("local LLM unreachable (mocked offline)"),
            ) as discover:
                # nothing to ask in this workspace: the local model is never contacted
                self.assertEqual(cli("sync", str(root), "--llm", "lmstudio")[0], 0)
                discover.assert_not_called()
                with patch("aec_orchestrator.adjudicate.runner.build_tasks", return_value=[task]):
                    self.assertEqual(cli("sync", str(root), "--llm", "lmstudio")[0], 2)
            qid = question(registry(root), "registry_conflict", key="status")["id"]
            code, out = cli("decide", qid, "--project", str(root), "--value", "published")
            self.assertEqual(code, 0)
            self.assertIn("run 'sync' to apply it", out)


if __name__ == "__main__":
    unittest.main()
