# SPDX-License-Identifier: Apache-2.0
"""Regression tests for the bugs found in the full review before release 0.2.0."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from aec_orchestrator.adapters import adapter_cards
from aec_orchestrator.agent_kit.hooks._common import detect_privacy_leaks
from aec_orchestrator.agent_kit.hooks.safety_and_privacy_guard import evaluate_pre_action
from aec_orchestrator.agent_kit.hooks.session_briefing import evaluate_session_start
from aec_orchestrator.agent_kit.hooks.workspace_consistency_check import evaluate_session_stop
from aec_orchestrator.cli import main
from aec_orchestrator.contract import card_check
from aec_orchestrator.monitor import Workspace, build_snapshot, record_decision
from aec_orchestrator.monitor.decisions import load_decisions
from aec_orchestrator.monitor.runs import abort_reason, load_runs, plan_run, start_run
from aec_orchestrator.monitor.snapshot import history_point
from aec_orchestrator.project_profile import load_project_profile
from aec_orchestrator.sync import load_registry, run_sync
from aec_orchestrator.sync.discover import discover
from aec_orchestrator.sync.reconcile import resolve_entity

from sync_fixtures import GR, RP, SHA, SyncWorkspace, _container, _rev

PROBLEM_SHA = {
    "discrepancy_id": "disc_1", "type": "sha256_mismatch_same_revision", "container_id": GR, "field_name": "sha256",
    "cde_value": "aaaa (A)", "other_value": "bbbb (B)", "other_source": "cde_b", "severity": "warning",
    "note": "Revision 'C' has different content.", "resolution_status": "open",
}


def edit(path: Path, change) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def raw_registry(root: Path) -> dict:
    return json.loads((root / "_orchestrator" / "registry.json").read_text(encoding="utf-8"))


def entity(reg: dict, key: str) -> dict | None:
    return next((e for e in reg["entities"] if e["key"] == key), None)


def storeys_of(manifest: dict) -> list[dict]:
    return manifest["spatial_tree"][0]["children"][0]["children"]


def name_room(root: Path, name: str) -> None:
    edit(root / "ifc_out" / "00_manifest.json",
         lambda d: storeys_of(d)[1]["children"][0].update(name=name, attributes={"LongName": name}))
    edit(root / "ifc_out" / "model.compact.json", lambda d: d["elements"][0]["attributes"].update(LongName=name))


class RegistryFileTest(unittest.TestCase):
    def test_names_with_spaces_stay_readable_for_the_converters(self):
        with SyncWorkspace() as root:
            name_room(root, "Meeting room")
            run_sync(root)
            on_disk = raw_registry(root)
            self.assertEqual(card_check.validate_context(on_disk), [])
            item = next(e for e in on_disk["entities"] if e["type"] == "space" and "%20" in e["key"])
            self.assertIn(" ", item["key_raw"])
            self.assertEqual(item["key_raw"].replace(" ", "%20"), item["key"])
            loaded = load_registry(Workspace.open(root))
            self.assertIsNotNone(entity(loaded, item["key_raw"]))
            self.assertNotIn("key_raw", json.dumps(loaded))

    def test_second_sync_leaves_the_file_unchanged(self):
        with SyncWorkspace() as root:
            name_room(root, "Meeting room")
            run_sync(root)
            first = (root / "_orchestrator" / "registry.json").read_bytes()
            run_sync(root)
            self.assertEqual(first, (root / "_orchestrator" / "registry.json").read_bytes())

    def test_lower_case_revision_is_one_entity(self):
        with SyncWorkspace() as root:
            def lower(d):
                c = d["containers"][0]
                c["current_revision"] = "c"
                for r in c["revisions"]:
                    r["revision_id"] = r["revision_id"].lower()
            edit(root / "cde_out" / "prj01.cde.json", lower)
            run_sync(root)
            keys = [e["key"] for e in raw_registry(root)["entities"] if e["type"] == "revision" and GR in e["key"]]
            self.assertEqual(len(keys), len({k.upper() for k in keys}), keys)


class QuestionTest(unittest.TestCase):
    def test_content_conflict_stays_after_sync(self):
        with SyncWorkspace() as root:
            edit(root / "cde_out" / "prj01.cde.json", lambda d: d.update(discrepancies=[PROBLEM_SHA]))
            ws = Workspace.open(root)
            run_sync(root)
            titles = [q["title"] for q in build_snapshot(ws)["questions"]]
            self.assertTrue(any("sha256" in t for t in titles), titles)

    def test_status_conflict_of_cde_json_is_replaced_by_the_registry(self):
        with SyncWorkspace() as root:
            status = {**PROBLEM_SHA, "type": "status_mismatch_register_vs_plankopf", "field_name": "status"}
            edit(root / "cde_out" / "prj01.cde.json", lambda d: d.update(discrepancies=[status]))
            run_sync(root)
            kinds = [q["kind"] for q in build_snapshot(Workspace.open(root))["questions"]]
            self.assertNotIn("cde_discrepancy", kinds)

    def test_hooks_do_not_list_answered_questions(self):
        with SyncWorkspace() as root:
            run_sync(root)
            ws = Workspace.open(root)
            q = next(q for q in build_snapshot(ws)["questions"] if q["key"] == "status" and q["state"] == "open")
            record_decision(ws, q, value="published")
            run_sync(root)
            open_ids = sorted(x["id"] for x in build_snapshot(ws)["questions"] if x["state"] == "open")
            self.assertNotIn(q["id"], open_ids)
            self.assertEqual(evaluate_session_start(root)["workspace"]["open_questions"], open_ids)
            self.assertEqual(evaluate_session_stop(root)["open_questions"], open_ids)

    def test_drawing_room_finds_the_building_level(self):
        with SyncWorkspace() as root:
            def two_buildings(d):
                buildings = d["spatial_tree"][0]["children"]
                buildings[0]["name"] = "B1"
                buildings.append({"ifc_class": "IfcBuilding", "global_id": "B9", "name": "B2", "children": [
                    {"ifc_class": "IfcBuildingStorey", "global_id": "T0", "name": "Erdgeschoss", "elevation_m": 0.0, "children": []}]})
            edit(root / "ifc_out" / "00_manifest.json", two_buildings)
            run_sync(root)
            reg = raw_registry(root)
            kinds = [q["kind"] for q in reg["open_questions"]]
            self.assertNotIn("cross_storey_room_match", kinds)
            rooms = [e for e in reg["entities"] if e["type"] == "space" and e["key"].endswith("1.04")]
            self.assertEqual(len(rooms), 1, [e["key"] for e in rooms])
            self.assertEqual({m.split(":", 1)[0] for m in rooms[0]["members"]}, {"ifc", "drawing"})

            # the same room number on the same level of both buildings: nobody can tell, so nothing is joined
            edit(root / "ifc_out" / "00_manifest.json", lambda d: d["spatial_tree"][0]["children"][1]["children"].append(
                {"ifc_class": "IfcBuildingStorey", "global_id": "T1", "name": "1. Obergeschoss", "elevation_m": 3.2, "children": [
                    {"ifc_class": "IfcSpace", "global_id": "SP2", "name": "1.04", "attributes": {}}]}))
            run_sync(root)
            rooms = [e for e in raw_registry(root)["entities"] if e["type"] == "space" and e["key"].endswith("1.04")]
            self.assertEqual(len(rooms), 3, [e["key"] for e in rooms])


class DecisionLogTest(unittest.TestCase):
    def test_missing_final_newline_does_not_swallow_the_next_answer(self):
        with SyncWorkspace() as root:
            run_sync(root)
            ws = Workspace.open(root)
            qs = build_snapshot(ws)["questions"]
            record_decision(ws, qs[0], value="a")
            path = root / "_orchestrator" / "decisions.jsonl"
            path.write_text(path.read_text(encoding="utf-8").rstrip("\n"), encoding="utf-8")
            record_decision(ws, qs[1], value="b")
            self.assertEqual([d["value"] for d in load_decisions(ws)], ["a", "b"])

    def test_title_with_an_address_is_withheld(self):
        with SyncWorkspace() as root:
            (root / "raw" / "mail" / "other.md").write_text(
                '---\nsubject: "Lunch with someone@office.example"\ndate: "2026-03-02"\n---\n\nbody\n', encoding="utf-8")
            ws = Workspace.open(root)
            q = next(q for q in build_snapshot(ws)["questions"] if q["kind"] == "mail_unlinked" and "Lunch" in q["title"])
            entry, _ = record_decision(ws, q, value="not_project_related")
            self.assertNotIn("@", json.dumps(entry))

    def test_new_evidence_on_the_same_answer_is_recorded(self):
        with SyncWorkspace() as root:
            run_sync(root)
            ws = Workspace.open(root)
            q = build_snapshot(ws)["questions"][0]
            record_decision(ws, q, value="x")
            entry, appended = record_decision(ws, q, value="x", evidence_refs=["doc:transmittal-7"])
            self.assertTrue(appended)
            self.assertEqual(entry["evidence_refs"], ["doc:transmittal-7"])
            self.assertFalse(record_decision(ws, q, value="x", evidence_refs=["doc:transmittal-7"])[1])

    def test_history_counts_more_than_200_answers(self):
        with SyncWorkspace() as root:
            ws = Workspace.open(root)
            q = build_snapshot(ws)["questions"][0]
            for i in range(203):
                record_decision(ws, q, value=f"v{i}")
            self.assertEqual(history_point(build_snapshot(ws))["decisions"], 203)


class PrivacyTest(unittest.TestCase):
    def test_windows_paths_and_umlaut_domains_are_found(self):
        home = "C:" + r"\Users" + "\\"             # put together here, so that no scanner takes it for a real path
        for text in (home + r"Some Person\plan.pdf", json.dumps(home + r"someone\plan.pdf"), home.replace("\\", "/") + "someone/plan.pdf",
                     "info@m\u00fcller-bau.example", "file://" + "/Users" + "/someone/x"):
            self.assertTrue(detect_privacy_leaks(text), text)
        for text in ("https://example.org/home/page", "Index C, 1:100", "revision:PRJ01/C"):
            self.assertEqual(detect_privacy_leaks(text), [], text)

    def test_guard_asks_before_destructive_commands(self):
        for command in ("git push origin main --force", "rm -r -f raw", "git push -f", "git push --force-with-lease",
                        "rm -f -r build", "rm --recursive --force build"):
            self.assertEqual(evaluate_pre_action({"action": "run_command", "command": command})["decision"], "ask", command)
        for command in ("git push origin main", "git push origin feature-f", "rm note.txt"):
            self.assertEqual(evaluate_pre_action({"action": "run_command", "command": command})["decision"], "allow", command)


class UnknownValueTest(unittest.TestCase):
    def test_unknown_is_no_statement(self):
        def rec(tool, value, confidence="high"):
            return {"key": "status", "value": value, "confidence": confidence, "origin": "observed", "tool": tool,
                    "claim_id": f"{tool}-{value}", "card_id": tool, "source_sha256": tool, "source_filename": tool}
        for records, value, questions in (
            ([rec("a", "published"), rec("b", "unknown")], "published", 0),
            ([rec("a", "unknown"), rec("a", "published")], "published", 0),
            ([rec("a", "unknown")], "unknown", 0),
            ([rec("a", "published"), rec("b", "shared"), rec("c", "unknown")], None, 1),
        ):
            resolved, asked = resolve_entity("container:X", records, {}, {})
            self.assertEqual((resolved["status"]["value"], len(asked)), (value, questions), records)


class AdapterTest(unittest.TestCase):
    def cards(self, root: Path) -> list[dict]:
        return [c for c, _path in adapter_cards(Workspace.open(root))]

    def test_one_unsafe_text_does_not_drop_the_whole_register(self):
        with SyncWorkspace() as root:
            def spoil(d):
                d["containers"][0]["title"] = "see C:" + r"\Users" + r"\someone\plan.pdf"
                d["containers"][1]["title"] = "ask info@office.example"
            edit(root / "cde_out" / "prj01.cde.json", spoil)
            name = root / "pdf_markdown_out" / f"{RP}_C01" / f"{RP}_C01.json"
            edit(name, lambda d: d.update(title="Report for info@office.example"))
            run_sync(root)
            reg = raw_registry(root)
            self.assertEqual([c for c in reg["cards"] if c["state"] == "invalid"], [])
            self.assertIsNotNone(entity(reg, f"container:{GR}"))
            text = json.dumps(reg)
            self.assertNotIn("office.example", text)
            self.assertNotIn("someone", text)
            self.assertTrue(any("left out" in w for c in self.cards(root) for w in c["warnings"]))

    def test_ifc_room_role_and_area_with_its_own_unit(self):
        area = {"value": 200.0, "ifc_quantity_type": "IfcQuantityArea", "unit": "square foot"}
        for fields, role, m2 in (
            ({"object_type": "HVAC plenum"}, "mep_space", None),
            ({"properties": {"Pset_SpaceThermalRequirements": {"SpaceTemperature": {"value": 20.0}}}}, "architectural_room", None),
            ({"properties": {"PSet_Revit_Mechanical - Flow": {"Airflow": {"value": 50.0}}}}, "mep_space", None),
            ({"quantities": {"Qto_SpaceBaseQuantities": {"NetFloorArea": area}}}, "architectural_room", None),
            ({"quantities": {"Qto_SpaceBaseQuantities": {"NetFloorArea": {**area, "si_value": 18.5806}}}}, "architectural_room", 18.5806),
        ):
            with self.subTest(fields=fields), SyncWorkspace() as root:
                def change(d, fields=fields):
                    space = next(e for e in d["elements"] if e["ifc_class"] == "IfcSpace" and e["global_id"] == "SP104")
                    space.update({"properties": {}, "quantities": {}, **fields})
                edit(root / "ifc_out" / "model.compact.json", change)
                claims = {c["key"]: c["value"] for card in self.cards(root) for s in card["subjects"] if s["ref"] == "space:SP104" for c in s["claims"]}
                self.assertEqual(claims["space.role"], role)
                self.assertEqual(claims.get("space.area_m2"), m2)

    def test_container_with_a_space_does_not_drop_the_register(self):
        with SyncWorkspace() as root:
            edit(root / "cde_out" / "prj01.cde.json", lambda d: d["containers"].append(
                _container("Plan 01 EG", "A", "WIP", "S0", "00", "Drawing", [_rev("A", "WIP", "S0", "Plan 01 EG_A.pdf", "")])))
            run_sync(root)
            reg = raw_registry(root)
            self.assertEqual([c["errors"] for c in reg["cards"] if c["state"] == "invalid"], [])
            self.assertIsNotNone(entity(reg, f"container:{GR}"))
            self.assertEqual(card_check.validate_context(reg), [])

    def test_map_coordinates_are_converted_to_metres(self):
        with SyncWorkspace() as root:
            def mm(d):
                d["units"]["length_to_meter_scale"] = 0.001
                d["georeferencing"] = {"map_conversions": [{"Eastings": 445000000.0, "map_unit_scale": 0.001}]}
            path = root / "ifc_out" / "00_manifest.json"
            edit(path, mm)

            def eastings():
                card = next(c for c in self.cards(root) if c["producer"]["schema"] == "ifc.manifest/1")
                return [(c["value"], c["confidence"]) for s in card["subjects"] for c in s["claims"] if c["key"] == "geo.eastings"]
            self.assertEqual(eastings(), [(445000.0, "exact")])
            edit(path, lambda d: d["georeferencing"]["map_conversions"][0].pop("map_unit_scale"))
            self.assertEqual(eastings(), [(445000.0, "medium")])
            edit(path, lambda d: d["georeferencing"]["map_conversions"][0].update(map_unit_source="unreadable"))
            self.assertEqual(eastings(), [])

    def test_drawing_evidence_points_at_existing_values(self):
        with SyncWorkspace() as root:
            native = root / "vectorpdf_out" / "GR_RevC.json"
            edit(native, lambda d: d["pages"][0]["plankopf"].update(raw_lines=["1. Obergeschoss", "OKFF +3.20"]))
            card = next(c for c in self.cards(root) if c["source"]["sha256"] == SHA["gr_c"] and c["producer"]["schema"] == "vectorpdf.drawing/1"
                        and c["source"]["filename"].endswith("RevC.pdf"))
            data = json.loads(native.read_text(encoding="utf-8"))
            keys = {c["key"] for s in card["subjects"] for c in s["claims"]}
            self.assertLessEqual({"finished_floor_elevation_m", "level_code"}, keys)
            for s in card["subjects"]:
                for c in s["claims"]:
                    if not c["evidence"].startswith("native:/"):
                        continue
                    node = data
                    for part in c["evidence"][len("native:/"):].split("/"):
                        part = part.replace("~1", "/").replace("~0", "~")
                        node = node[int(part)] if isinstance(node, list) else node[part]


class SettingsTest(unittest.TestCase):
    def test_unreadable_settings_are_reported_and_block_runs(self):
        with SyncWorkspace() as root:
            path = root / "_orchestrator" / "agent_settings.json"
            path.write_text(path.read_text(encoding="utf-8")[:-5], encoding="utf-8")
            ws = Workspace.open(root)
            snap = build_snapshot(ws)
            self.assertFalse(snap["hub"]["settings_ok"])
            self.assertTrue(snap["hub"]["settings_problems"])
            with self.assertRaisesRegex(ValueError, "agent_settings.json"):
                plan_run(ws, "ifc-json", ["raw"])

    def test_settings_saved_with_a_byte_order_mark_are_used(self):
        with SyncWorkspace() as root:
            path = root / "_orchestrator" / "agent_settings.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["mcp"]["hub"]["allow_runs"] = False
            path.write_text(json.dumps(data), encoding="utf-8-sig")
            ws = Workspace.open(root)
            self.assertEqual(ws.settings_source, "_orchestrator/agent_settings.json")
            self.assertTrue(build_snapshot(ws)["hub"]["settings_ok"])
            with self.assertRaisesRegex(ValueError, "switched off"):
                plan_run(ws, "ifc-json", ["raw"])

    def test_empty_outputs_block_does_not_crash(self):
        with SyncWorkspace() as root:
            edit(root / "_orchestrator" / "agent_settings.json", lambda d: d["workspace_layout"].update(outputs=None))
            build_snapshot(Workspace.open(root))

    def test_broken_project_profile_is_an_error_not_a_silent_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            orch = Path(tmp) / "_orchestrator"
            orch.mkdir()
            (orch / "project_profile.json").write_text('{"national_annex": ', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "project_profile.json"):
                load_project_profile(Path(tmp))
            (orch / "project_profile.json").write_text('{"container_id_regex": "(("}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "container_id_regex"):
                load_project_profile(Path(tmp))
        with SyncWorkspace() as root:
            (root / "_orchestrator" / "project_profile.json").write_text("{", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = main(["sync", str(root)])
            self.assertEqual(code, 2)
            self.assertIn("project_profile.json", err.getvalue())


class RunTest(unittest.TestCase):
    def run_fake(self, root: Path, source: str, name: str = "a.ifc") -> dict:
        script = root.parent / "fake.py"
        script.write_text(source, encoding="utf-8")
        (root / name).write_text("x", encoding="utf-8")
        edit(root / "_orchestrator" / "agent_settings.json",
             lambda d: d["series"]["ifc-json"].update(cli=f"{sys.executable} {script}", env_cmd=None))
        ws = Workspace.open(root)
        start_run(ws, plan_run(ws, "ifc-json", [name]), wait=True)
        return load_runs(ws)[0]

    def test_output_in_another_encoding_still_finishes(self):
        with SyncWorkspace() as root:
            run = self.run_fake(root, "import sys\nsys.stdout.buffer.write(b'caf\\xe9 done\\n')\n")
            self.assertEqual(run["status"], "finished")

    def test_converter_gets_no_input_stream(self):
        with SyncWorkspace() as root:
            run = self.run_fake(root, "import sys\nprint('read', repr(sys.stdin.read()))\n")
            log = (root / run["log"]).read_text(encoding="utf-8")
            self.assertIn("read ''", log)

    def test_log_names_no_computer_and_no_home_folder(self):
        import socket

        with SyncWorkspace() as root:
            run = self.run_fake(root, "print('ok')\n")
            self.assertNotEqual(run["server_host"], socket.gethostname())
            self.assertNotIn(str(Path.home()), run["command"])
            dead = {**run, "status": "running", "server_pid": 2**22 + 12345}
            self.assertIn("no longer running", abort_reason(dead) or "")


class SmallFixesTest(unittest.TestCase):
    def test_one_private_value_does_not_cost_a_whole_converter_card(self):
        with SyncWorkspace() as root:
            ws = Workspace.open(root)
            card = json.loads(json.dumps(next(c for c, n in adapter_cards(ws) if n.endswith("00_manifest.json"))))
            card["producer"]["tool"], card["warnings"] = "haparchida-ifc-json", ["read /media/kim/model.ifc"]
            subject = next(s for s in card["subjects"] if s["type"] == "space")
            extra = {**{k: v for k, v in subject["claims"][0].items() if k != "unit"}, "key": "space.name", "value": "kim@b\u00fcro-beispiel.example", "raw": "x"}
            subject["claims"] = [c for c in subject["claims"] if c["key"] != "space.name"] + [extra]
            card_check.finalize_card(card)
            self.assertEqual([e for e in card_check.validate_card(card) if not e.endswith("are not allowed in cards")], [])
            self.assertTrue(card_check.validate_card(card))
            path = root / "ifc_out" / "model.card.json"
            path.write_text(json.dumps(card), encoding="utf-8")
            entry = next(e for e in discover(ws) if e["path"] == "ifc_out/model.card.json")
            self.assertEqual((entry["state"], entry["errors"]), ("ok", []))
            used = json.dumps(entry["card"], ensure_ascii=False)
            self.assertNotIn("beispiel", used)
            self.assertNotIn("/media/", used)
            self.assertIn("1 value(s)", used)
            self.assertEqual(len(entry["card"]["subjects"]), len(card["subjects"]))

    def test_a_file_you_called_different_is_listed_as_unmatched(self):
        with SyncWorkspace() as root:
            run_sync(root)
            ws = Workspace.open(root)
            q = next(q for q in build_snapshot(ws)["questions"] if q["kind"] == "changed_content")
            record_decision(ws, q, value="different_document")
            run_sync(root)
            names = [u["filename"] for u in raw_registry(root)["unmatched"]["artifacts"]]
            self.assertTrue(any("DT-0404" in n for n in names), names)

    def test_tile_shows_warnings_when_no_question_is_open(self):
        with SyncWorkspace() as root:
            run_sync(root)
            (root / "cde_out" / "bad.cde.json").write_text("{broken", encoding="utf-8")
            tile = next(t for t in build_snapshot(Workspace.open(root))["series"] if t["tool"] == "cde-json")
            self.assertTrue(tile["warnings"])
            self.assertNotEqual(tile["state"], "ok")

    def test_files_with_values_of_the_wrong_type_give_no_traceback(self):
        from aec_orchestrator.agent_kit.hooks.workspace_consistency_check import evaluate_session_stop

        damage = {
            "_orchestrator/registry.json": (
                lambda d: d.update(cards=5), lambda d: d.update(entities=5), lambda d: d["entities"].append(1), lambda d: d["entities"][0].update(claims=5),
                lambda d: d["entities"][0].update(resolved={"title": "x"}), lambda d: d.update(open_questions=5),
                lambda d: d.update(open_questions=[{"kind": "k", "source": "s", "key": "k", "values": ["x"]}]),
                lambda d: d.update(open_questions=[{"kind": "k", "source": "s", "key": "k", "severity": [1]}])),
            "cde_out/prj01.cde.json": (lambda d: d.update(containers=5), lambda d: d["containers"][0].update(revisions=5)),
            "ifc_out/00_manifest.json": (lambda d: d.update(source="x"),),
            "vectorpdf_out/GR_RevB.json": (lambda d: d.update(quality_audit=5), lambda d: d.update(pages={"z": 1}), lambda d: d["pages"][0].update(plankopf="x")),
        }
        with SyncWorkspace() as root:
            run_sync(root)
            for name, changes in damage.items():
                path = root / name
                before = path.read_bytes()
                for n, change in enumerate(changes):
                    with self.subTest(file=name, change=n):
                        edit(path, change)
                        evaluate_session_stop(root)
                        tiles = build_snapshot(Workspace.open(root))["series"]
                        if not name.startswith("_"):
                            self.assertTrue(any("could not be read" in w for t in tiles for w in t["warnings"]))
                    path.write_bytes(before)

    def test_settings_the_hub_reads_are_settings_the_stop_hook_accepts(self):
        from aec_orchestrator.agent_tools import validate_settings_file

        with SyncWorkspace() as root:
            path = root / "_orchestrator" / "agent_settings.json"
            path.write_text(path.read_text(encoding="utf-8"), encoding="utf-8-sig")
            self.assertEqual(validate_settings_file(path), [])
            path.write_bytes(b"\xff\xfe\x00")
            self.assertTrue(validate_settings_file(path))

    def test_odd_status_value_and_unwritable_page_give_no_traceback(self):
        with SyncWorkspace() as root:
            edit(root / "cde_out" / "prj01.cde.json", lambda d: d["containers"][0].update(current_status=["x"]))
            blocked = root / "file"
            blocked.write_text("x", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = main(["monitor", "--project", str(root), "--no-record", "--html", str(blocked / "page.html")])
            self.assertEqual(code, 2)
            self.assertIn("cannot write", err.getvalue())


class DashboardTest(unittest.TestCase):
    def test_refused_answer_is_not_shown_as_saved(self):
        import aec_orchestrator.monitor as monitor

        page = (Path(monitor.__file__).parent / "dashboard.html").read_text(encoding="utf-8")
        refused = page.index("sc.recorded === false")
        self.assertLess(refused, page.index('status.textContent = " saved"'))


if __name__ == "__main__":
    unittest.main()
