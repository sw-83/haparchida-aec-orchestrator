# SPDX-License-Identifier: Apache-2.0
"""Behaviour decided by the user after the series test (2026-12-13).

| Answer | Test |
|---|---|
| room data beyond Qto (property sets, other area quantities) | IfcRoomDataTests |
| several IFC models per project, one folder each | SeveralModelsTests |
| byte-identical files under other names: linked, then asked | TwinFileTests |
| older revisions: the sheet's status at issue is historical; repeat -> warning | OlderRevisionStatusTests |
| runs left by a stopped server are aborted and visible | AbortedRunTests |
| same-name property sets in ifc-json are asked about | DuplicatePsetQuestionTests |
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import unittest
from pathlib import Path

from aec_orchestrator.adapters import adapter_cards
from aec_orchestrator.monitor import Workspace, build_snapshot, collect, runs
from aec_orchestrator.monitor.dashboard import render_file
from aec_orchestrator.sync import run_sync

from sync_fixtures import GR, SHA, SyncWorkspace, _drawing, _rev, sha
from test_sync import decide, entity, links, registry


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _put(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")


def _space_claims(root: Path, gid: str = "SP104") -> dict:
    ifc = next(c for c, n in adapter_cards(Workspace.open(root)) if n.endswith("00_manifest.json"))
    space = next(s for s in ifc["subjects"] if s["ref"] == f"space:{gid}")
    return {c["key"]: c for c in space["claims"]}


class IfcRoomDataTests(unittest.TestCase):
    def _element(self, root: Path, **element) -> None:
        path = root / "ifc_out" / "model.compact.json"
        data = _json(path)
        data["elements"][0] = {"global_id": "SP104", "ifc_class": "IfcSpace", **element}
        _put(path, data)

    def test_area_from_an_authoring_tool_property_set(self):
        with SyncWorkspace() as root:
            self._element(root, properties={"PSet_Revit_Dimensions": {"Area": {"value": 30.14, "source": "direct"}}})
            area = _space_claims(root)["space.area_m2"]
            self.assertEqual((area["value"], area["confidence"]), (30.14, "medium"))
            self.assertEqual(area["method"], "adapter.ifc:properties.PSet_Revit_Dimensions.Area")
            self.assertNotIn("qualifiers", area)

    def test_area_from_another_area_quantity_comes_before_properties(self):
        with SyncWorkspace() as root:
            self._element(root,
                          quantities={"GSA Space Areas": {"GSA BIM Area": {"value": 13.9, "ifc_quantity_type": "IfcQuantityArea"}}},
                          properties={"PSet_Revit_Dimensions": {"Area": {"value": 99.0}}})
            area = _space_claims(root)["space.area_m2"]
            self.assertEqual((area["value"], area["method"]), (13.9, "adapter.ifc:quantities.GSA Space Areas.GSA BIM Area"))

    def test_standard_pset_and_base_quantities_keep_their_order(self):
        with SyncWorkspace() as root:
            self._element(root, quantities={"Qto_SpaceBaseQuantities": {"NetFloorArea": 24.1}},
                          properties={"Pset_SpaceCommon": {"NetPlannedArea": {"value": 23.0}}})
            area = _space_claims(root)["space.area_m2"]
            self.assertEqual((area["value"], area["confidence"], area["qualifiers"]),
                             (24.1, "high", {"area_basis": "net_floor_area"}))
            self._element(root, properties={"Pset_SpaceCommon": {"NetPlannedArea": {"value": 23.0}}})
            self.assertEqual(_space_claims(root)["space.area_m2"]["method"],
                             "adapter.ifc:properties.Pset_SpaceCommon.NetPlannedArea")

    def test_room_number_from_a_property_when_the_name_is_a_room_name(self):
        with SyncWorkspace() as root:
            manifest = _json(root / "ifc_out" / "00_manifest.json")
            space = manifest["spatial_tree"][0]["children"][0]["children"][1]["children"][0]
            space["name"], space["attributes"] = "Besprechung", {}
            _put(root / "ifc_out" / "00_manifest.json", manifest)
            self._element(root, properties={"PSet_Revit_Identity Data": {"Number": {"value": "1.04"}}})
            claims = _space_claims(root)
            self.assertEqual((claims["space.number"]["value"], claims["space.number"]["confidence"]), ("1.04", "medium"))
            self.assertEqual(claims["space.name"]["value"], "Besprechung")

    def test_planted_area_difference_becomes_a_conflict(self):
        with SyncWorkspace() as root:
            self._element(root, properties={"PSet_Revit_Dimensions": {"Area": {"value": 24.1}}})
            run_sync(root)
            area = entity(registry(root), "space:01/1.04")["resolved"]["space.area_m2"]
            self.assertEqual(area["state"], "conflict")


class SeveralModelsTests(unittest.TestCase):
    def test_each_model_folder_gives_one_card_with_its_discipline(self):
        with SyncWorkspace() as root:
            ifc = root / "ifc_out"
            mep = ifc / "Project_MEP_model"
            manifest = _json(ifc / "00_manifest.json")
            manifest["source"] = {**manifest["source"], "filename": "Project_MEP_model.ifc", "sha256": sha("mep")}
            _put(mep / "00_manifest.json", manifest)
            plumbing = ifc / "PRJ01-ARC-B1-XX-M3-P-0002"
            manifest["source"] = {**manifest["source"], "filename": "PRJ01-ARC-B1-XX-M3-P-0002.ifc", "sha256": sha("plu")}
            _put(plumbing / "00_manifest.json", manifest)
            cards = {n: c for c, n in adapter_cards(Workspace.open(root)) if n.endswith("00_manifest.json")}
            self.assertEqual(sorted(cards), ["ifc_out/00_manifest.json", "ifc_out/PRJ01-ARC-B1-XX-M3-P-0002/00_manifest.json",
                                             "ifc_out/Project_MEP_model/00_manifest.json"])

            def discipline(name):
                doc = next(s for s in cards[name]["subjects"] if s["ref"] == "doc")
                return next((c["value"] for c in doc["claims"] if c["key"] == "discipline"), None)

            self.assertEqual(discipline("ifc_out/00_manifest.json"), "architecture")  # role code A
            self.assertEqual(discipline("ifc_out/PRJ01-ARC-B1-XX-M3-P-0002/00_manifest.json"), "plumbing")
            self.assertEqual(discipline("ifc_out/Project_MEP_model/00_manifest.json"), "mep")
            self.assertEqual(collect.collect_ifc(Workspace.open(root))["counts"]["models"], 3)

            def method(name):
                doc = next(s for s in cards[name]["subjects"] if s["ref"] == "doc")
                return next(c["method"] for c in doc["claims"] if c["key"] == "discipline")

            # a folder named after the file: the discipline comes from the file name, not the folder
            self.assertEqual(method("ifc_out/Project_MEP_model/00_manifest.json"), "adapter.ifc:source.filename")
            run_sync(root)  # several models in one project sync without errors


class TwinFileTests(unittest.TestCase):
    TWIN_A = "PRJ01-ARC-B1-04-GR-0401"
    TWIN_B = "PRJ01-ARC-B1-05-GR-0501"

    def _twins(self, root: Path) -> None:
        cde = _json(root / "cde_out" / "prj01.cde.json")
        for cid, name in ((self.TWIN_A, "Sheet_0401.pdf"), (self.TWIN_B, "Sheet_0501.pdf")):
            cde["containers"].append({"container_id": cid, "current_revision": "A", "current_status": "WIP",
                                      "current_suitability": "S0", "current_phase": "LP5", "discipline": "ARC",
                                      "document_type": "Drawing", "level": "04", "title": "",
                                      "revisions": [_rev("A", "WIP", "S0", name, "")]})
        _put(root / "cde_out" / "prj01.cde.json", cde)
        for name in ("Sheet_0401.pdf", "Sheet_0501.pdf"):
            _put(root / "vectorpdf_out" / name.replace(".pdf", ".json"), _drawing(name, "", "", "", sha("twin")))

    def test_twin_files_are_linked_and_asked_about(self):
        with SyncWorkspace() as root:
            self._twins(root)
            run_sync(root)
            reg = registry(root)
            got = links(reg)
            self.assertEqual(got[(f"container:{self.TWIN_A}", "Sheet_0401.pdf")][0], "T4")
            self.assertEqual(got[(f"container:{self.TWIN_B}", "Sheet_0501.pdf")][0], "T4")
            twin = next(c for c in reg["cards"] if c["source"]["filename"] == "Sheet_0501.pdf")
            self.assertEqual(twin["state"], "twin")
            q = next(q for q in reg["open_questions"] if q["kind"] == "identical_files")
            self.assertEqual(sorted(v["value"] for v in q["values"]),
                             [f"container:{self.TWIN_A}", f"container:{self.TWIN_B}"])
            decide(root, q["id"], "only:Sheet_0401.pdf")
            run_sync(root)
            got = links(registry(root))
            self.assertIn((f"container:{self.TWIN_A}", "Sheet_0401.pdf"), got)
            self.assertNotIn((f"container:{self.TWIN_B}", "Sheet_0501.pdf"), got)

    def test_a_renamed_copy_without_its_own_container_stays_one_source(self):
        with SyncWorkspace() as root:
            run_sync(root)
            reg = registry(root)
            copy = next(c for c in reg["cards"] if c["source"]["filename"] == "Copy of plan.pdf")
            self.assertEqual(copy["state"], "duplicate")
            self.assertFalse([q for q in reg["open_questions"] if q["kind"] == "identical_files"])


class OlderRevisionStatusTests(unittest.TestCase):
    def _older(self, root: Path, *, rev_a: bool) -> None:
        # rev B's sheet shows S2 while the register now says S3 for it (the sheet was printed earlier)
        _put(root / "vectorpdf_out" / "GR_RevB.json",
             _drawing(f"{GR}_RevB.pdf", GR, "B", "Shared S2", SHA["gr_b"], [("1.04", "Meeting", "18.40")]))
        if rev_a:
            cde = _json(root / "cde_out" / "prj01.cde.json")
            gr = next(c for c in cde["containers"] if c["container_id"] == GR)
            gr["revisions"].insert(0, _rev("A", "Archived", "S1", f"{GR}_RevA.pdf", sha("gr_a")))
            _put(root / "cde_out" / "prj01.cde.json", cde)
            _put(root / "vectorpdf_out" / "GR_RevA.json",
                 _drawing(f"{GR}_RevA.pdf", GR, "A", "Shared S1", sha("gr_a")))

    def test_older_revision_status_is_historical_without_a_question(self):
        with SyncWorkspace() as root:
            self._older(root, rev_a=False)
            run_sync(root)
            reg = registry(root)
            suit = entity(reg, f"revision:{GR}/B")["resolved"]["suitability"]
            self.assertEqual((suit["state"], suit["value"]), ("historical", "S3"))
            self.assertFalse([q for q in reg["open_questions"]
                              if q["kind"] in {"registry_conflict", "status_history"} and q["source"] == f"revision:{GR}/B"])
            self.assertFalse([q for q in reg["open_questions"] if q["kind"] == "status_history"])
            # the current revision still asks, and points to a proven source
            current = next(q for q in reg["open_questions"] if q["kind"] == "registry_conflict" and q["key"] == "status")
            self.assertIn("issue history", current["text"])

    def test_two_older_revisions_warn_once_for_the_container(self):
        with SyncWorkspace() as root:
            self._older(root, rev_a=True)
            run_sync(root)
            reg = registry(root)
            self.assertEqual(entity(reg, f"revision:{GR}/A")["resolved"]["status"]["state"], "historical")
            warned = [q for q in reg["open_questions"] if q["kind"] == "status_history"]
            self.assertEqual([q["source"] for q in warned], [f"container:{GR}"])


class AbortedRunTests(unittest.TestCase):
    def _dead_pid(self) -> int:
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        proc.wait()
        return proc.pid

    def _log(self, root: Path, **started) -> None:
        line = {"schema": runs.RUN_SCHEMA, "run_id": "R-000000000001", "tool": "cde-json", "command": "cde-json convert",
                "inputs": ["raw"], "output_dir": "cde_out", "status": "running", "confirmed_by": "user", "via": "mcp",
                "started_at": "2026-12-13T09:00:00Z", **started}
        path = root / "_orchestrator" / "runs.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(line) + "\n", encoding="utf-8")

    def test_run_of_a_stopped_server_is_aborted_and_visible(self):
        with SyncWorkspace() as root:
            from datetime import datetime, timezone
            now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
            self._log(root, started_at=now, server_pid=self._dead_pid(), server_host=socket.gethostname())
            ws = Workspace.open(root)
            run = runs.get_run(ws, "R-000000000001")
            self.assertEqual((run["status"], run["reason"]), ("aborted", runs.SERVER_GONE))
            snap = build_snapshot(ws)
            self.assertEqual(snap["hub"]["runs_aborted"], 1)
            self.assertIn("Aborted", render_file(snap))
            self.assertEqual(runs.mark_aborted_runs(ws), ["R-000000000001"])
            self.assertEqual(runs.mark_aborted_runs(ws), [])  # logged once
            last = (root / "_orchestrator" / "runs.jsonl").read_text(encoding="utf-8").splitlines()[-1]
            self.assertEqual(json.loads(last)["status"], "aborted")

    def test_live_server_keeps_running_and_old_runs_without_a_pid_are_aborted(self):
        with SyncWorkspace() as root:
            from datetime import datetime, timezone
            now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
            import os
            self._log(root, started_at=now, server_pid=os.getpid(), server_host=socket.gethostname())
            self.assertEqual(runs.get_run(Workspace.open(root), "R-000000000001")["status"], "running")
            self._log(root, started_at="2026-12-11T09:00:00Z")  # an older record without server fields
            run = runs.get_run(Workspace.open(root), "R-000000000001")
            self.assertEqual((run["status"], run["reason"]), ("aborted", runs.TOO_OLD))

    def test_server_exit_stops_its_runs(self):
        with SyncWorkspace() as root:
            ws = Workspace.open(root)
            plan = {"tool": "cde-json", "argv": [sys.executable, "-c", "import time; time.sleep(30)"],
                    "display": "sleep", "output_dir": "cde_out", "inputs": ["raw"]}
            entry = runs.start_run(ws, plan)
            for _ in range(100):
                if entry["run_id"] in runs._ACTIVE:
                    break
                import time
                time.sleep(0.05)
            self.assertEqual(runs.stop_active_runs(), [entry["run_id"]])
            run = runs.get_run(ws, entry["run_id"])
            self.assertEqual((run["status"], run["reason"]), ("aborted", runs.STOPPED_BY_EXIT))

    @unittest.skipIf(sys.platform == "win32", "POSIX signal test")
    def test_sigterm_to_the_server_still_logs_its_runs_as_aborted(self):
        script = (
            "import sys, time\n"
            "from pathlib import Path\n"
            "from aec_orchestrator.monitor import Workspace, runs\n"
            "ws = Workspace.open(Path(sys.argv[1]))\n"
            "runs.install_stop_signals()\n"
            "plan = {'tool': 'cde-json', 'argv': [sys.executable, '-c', 'import time; time.sleep(60)'],\n"
            "        'display': 'sleep', 'output_dir': 'cde_out', 'inputs': ['raw']}\n"
            "entry = runs.start_run(ws, plan)\n"
            "while entry['run_id'] not in runs._ACTIVE:\n"
            "    time.sleep(0.05)\n"
            "print(entry['run_id'], flush=True)\n"
            "time.sleep(60)\n"
        )
        import os
        import signal
        with SyncWorkspace() as root:
            repo = Path(__file__).resolve().parents[1]
            env = dict(os.environ, PYTHONPATH=str(repo), PYTHONDONTWRITEBYTECODE="1")
            proc = subprocess.Popen([sys.executable, "-c", script, str(root)], stdout=subprocess.PIPE, text=True, env=env)
            run_id = proc.stdout.readline().strip()
            proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=20)
            proc.stdout.close()
            run = runs.get_run(Workspace.open(root), run_id)
            self.assertEqual((run["status"], run["reason"]), ("aborted", runs.STOPPED_BY_EXIT))


class DuplicatePsetQuestionTests(unittest.TestCase):
    def test_manifest_summary_becomes_a_question(self):
        with SyncWorkspace() as root:
            manifest = _json(root / "ifc_out" / "00_manifest.json")
            manifest["audit"] = {"duplicate_property_sets": {"Mechanical": {"elements": 249, "differing_elements": 225, "disjoint_elements": 24}}}
            _put(root / "ifc_out" / "00_manifest.json", manifest)
            snap = build_snapshot(Workspace.open(root))
            q = next(q for q in snap["questions"] if q["kind"] == "ifc_duplicate_pset")
            self.assertIn("'Mechanical'", q["title"])
            self.assertEqual(sorted(o["value"] for o in q["options"] if o["kind"] == "option"), ["keep_apart", "mergeable"])
            shown = {v["label"]: v["value"] for v in q["values"]}
            self.assertEqual((shown["Same property, different values"], shown["Copies share no property"]), ("225", "24"))


if __name__ == "__main__":
    unittest.main()
