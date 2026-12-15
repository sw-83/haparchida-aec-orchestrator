# SPDX-License-Identifier: Apache-2.0
"""The inspector's read-only monitor, questions, decision log, history, dashboard and runs."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import unittest
from unittest import mock

from aec_orchestrator.agent_kit import AGENT_KIT_DIR
from aec_orchestrator.agent_kit.hooks.session_briefing import evaluate_session_start
from aec_orchestrator.agent_tools import validate_agent_kit, validate_inspector_parts
from aec_orchestrator.cli import main as cli_main
from aec_orchestrator.monitor import Workspace, build_snapshot, record_decision, record_history
from aec_orchestrator.monitor import collect, runs
from aec_orchestrator.monitor.dashboard import render_app, render_file
from aec_orchestrator.monitor.questions import find_question, question_id

from monitor_fixtures import DT, GR, TempWorkspace, stub_command

NOW = "2026-12-11T09:00:00Z"


def by_tool(snap):
    return {t["tool"]: t for t in snap["series"]}


def open_kinds(snap):
    return sorted(q["kind"] for q in snap["questions"] if q["state"] == "open")


def cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli_main(list(argv))
    return code, out.getvalue() + err.getvalue()


class CollectorTest(unittest.TestCase):
    def test_every_converter_tile(self):
        with TempWorkspace() as root:
            snap = build_snapshot(Workspace.open(root), now=NOW)
        tiles = by_tool(snap)
        self.assertEqual(list(tiles), list(collect.SERIES_ORDER))
        cde = tiles["cde-json"]
        self.assertEqual(cde["state"], "needs_you")
        self.assertEqual(cde["counts"]["containers"], 2)
        self.assertEqual(cde["counts"]["events"], 3)  # embedded + history, deduplicated by event_id
        self.assertEqual(cde["charts"]["status"], [{"label": "Published", "value": 1}, {"label": "WIP", "value": 1}])
        weeks = [r["label"] for r in cde["charts"]["events_per_week"]]
        self.assertEqual(weeks[0], "2026-W44")
        self.assertEqual(weeks[-1], "2026-W49")
        self.assertEqual(len(weeks), 6)  # empty weeks are filled with zero
        self.assertEqual(tiles["ifc-json"]["counts"]["roundtrip_errors"], 1)
        self.assertEqual(tiles["vectorpdf-json"]["counts"]["drawings"], 3)  # the non-drawing JSON is skipped
        self.assertEqual(tiles["vectorpdf-json"]["charts"]["revisions_per_plan"][0], {"label": GR, "value": 2})
        self.assertEqual(tiles["pdf-markdown"]["counts"]["pages"], 3)
        self.assertEqual(tiles["outlook-markdown"]["counts"], {"notes": 2, "linked": 1, "unlinked": 1})
        self.assertTrue(tiles["outlook-markdown"]["manual"])
        self.assertEqual(tiles["dms_ecm-json"]["state"], "in_development")
        self.assertTrue(all(t["last_run"] is None or not t["last_run"].endswith("+00:00") for t in tiles.values()))
        self.assertTrue(all(not k.startswith("_") for t in tiles.values() for k in t))

    def test_empty_workspace(self):
        with TempWorkspace() as root:
            empty = root.parent / "EMPTY"
            empty.mkdir()
            snap = build_snapshot(Workspace.open(empty), now=NOW)
        self.assertEqual(snap["question_counts"], {"open": 0, "decided": 0, "dismissed": 0})
        self.assertEqual({t["state"] for t in snap["series"]}, {"no_output", "in_development"})
        self.assertEqual(snap["hub"]["settings"], "defaults")

    def test_large_json_needs_a_format_marker(self):
        with TempWorkspace() as root:
            big = root / "cde_out" / "huge.cde.json"
            big.write_text('{"padding": "' + "x" * 6000 + '", "schema": "cde.project/1"}', encoding="utf-8")
            with mock.patch.object(collect, "JSON_FULL_PARSE_MAX_BYTES", 2000):
                tile = by_tool(build_snapshot(Workspace.open(root), now=NOW))["cde-json"]
        self.assertTrue(any("huge.cde.json" in w for w in tile["warnings"]))
        self.assertEqual(tile["counts"]["projects"], 2)

    def test_paths_stay_inside_the_project(self):
        with TempWorkspace() as root:
            for bad in ("../x", "/etc/passwd", "D:\\exports\\x", "a/../../x", ""):
                with self.assertRaises(ValueError, msg=bad):
                    collect.resolve_inside(root, bad)
            self.assertEqual(collect.resolve_inside(root, "cde_out"), root / "cde_out")


class MailLinkedBySyncTest(unittest.TestCase):
    def test_note_linked_in_the_registry_is_no_longer_a_question(self):
        from aec_orchestrator.contract import card_check

        with TempWorkspace() as root:
            before = open_kinds(build_snapshot(Workspace.open(root), now=NOW))
            # what sync writes when a note's subject or attachment names a container
            registry = {"schema": card_check.REGISTRY_SCHEMA_ID, "entities": [
                {"key": f"container:{DT}", "type": "container", "claims": [
                    {"tool": "haparchida-outlook-markdown", "key": "container_id", "value": DT,
                     "source_filename": "unlinked.md"}]}], "open_questions": []}
            (root / "_orchestrator" / "registry.json").write_text(json.dumps(registry), encoding="utf-8")
            snapshot = build_snapshot(Workspace.open(root), now=NOW)
            after = open_kinds(snapshot)
            tile = next(t for t in snapshot["series"] if t["tool"] == "outlook-markdown")
        self.assertIn("mail_unlinked", before)
        self.assertNotIn("mail_unlinked", after)
        self.assertEqual((tile["counts"]["linked"], tile["counts"]["unlinked"]), (tile["counts"]["notes"], 0))


class PdfPageListTest(unittest.TestCase):
    def test_page_lists_in_record_and_summary_shape(self):
        # the JSON record writes {page, reason}; the conversion summary writes integers
        self.assertEqual(collect._page_numbers([{"page": 10, "reason": "complex vector drawing"}, {"page": "11"}]), [10, 11])
        self.assertEqual(collect._page_numbers([3, "4", 3]), [3, 4])
        self.assertEqual(collect._page_numbers([{"reason": "no page"}, None, "x"]), [])
        self.assertEqual(collect._page_numbers(None), [])


class QuestionTest(unittest.TestCase):
    def test_questions_and_answer_options(self):
        with TempWorkspace() as root:
            snap = build_snapshot(Workspace.open(root), now=NOW)
        self.assertEqual(
            open_kinds(snap),
            [
                "cde_discrepancy",
                "ifc_roundtrip_error",
                "mail_unlinked",
                "pdf_low_coverage",
                "pdf_pages_not_converted",
                "vectorpdf_needs_review",
                "vectorpdf_revision_mismatch",
            ],
        )
        qs = snap["questions"]
        self.assertEqual(qs[0]["kind"], "ifc_roundtrip_error")  # errors first
        for q in qs:
            self.assertRegex(q["id"], r"^Q-[0-9a-f]{8}$")
            self.assertEqual(q["options"][-2:], [
                {"value": "custom", "label": "Enter your own value", "kind": "custom"},
                {"value": "dismiss", "label": "Dismiss (not relevant)", "kind": "dismiss"},
            ])
        kinds = {q["kind"]: q for q in qs}
        rev = kinds["vectorpdf_revision_mismatch"]
        self.assertEqual([o["value"] for o in rev["options"][:2]], ["C", "B"])
        mail = kinds["mail_unlinked"]
        values = [o["value"] for o in mail["options"]]
        self.assertIn(GR, values)
        self.assertIn(DT, values)
        self.assertNotIn("Minutes.pdf", values)  # context values are not answer buttons
        self.assertEqual(mail["values"][1]["value"], "Minutes.pdf")
        self.assertEqual(mail["waiting_since"], "2026-01-15")
        self.assertEqual(snap["hub"]["oldest_waiting"], "2026-01-15")

    def test_ids_are_stable_and_follow_the_values(self):
        with TempWorkspace() as root:
            ws = Workspace.open(root)
            a = [q["id"] for q in build_snapshot(ws, now=NOW)["questions"]]
            b = [q["id"] for q in build_snapshot(ws, now="2027-01-01T00:00:00Z")["questions"]]
            self.assertEqual(a, b)
        values = [{"value": "C"}, {"value": "B"}]
        self.assertEqual(question_id("k", "s", "key", values), question_id("k", "s", "key", list(reversed(values))))
        self.assertNotEqual(question_id("k", "s", "key", values), question_id("k", "s", "key", [{"value": "D"}]))


class DecisionTest(unittest.TestCase):
    def test_decide_supersede_dismiss_and_repeat(self):
        with TempWorkspace() as root:
            ws = Workspace.open(root)
            snap = build_snapshot(ws, now=NOW)
            q = next(q for q in snap["questions"] if q["kind"] == "vectorpdf_revision_mismatch")
            first, appended = record_decision(ws, q, value="B", note="title block checked", at="2026-12-11T09:00:00Z")
            self.assertTrue(appended)
            again, appended = record_decision(ws, q, value="B", note="title block checked")
            self.assertFalse(appended)
            self.assertEqual(again["decision_id"], first["decision_id"])
            second, appended = record_decision(ws, q, value="C", at="2026-12-11T10:00:00Z")
            self.assertTrue(appended)
            self.assertEqual(second["supersedes"], first["decision_id"])
            log = (root / "_orchestrator" / "decisions.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(log), 2)
            after = build_snapshot(ws, now=NOW)
            self.assertEqual(find_question(after["questions"], q["id"])["state"], "decided")
            self.assertEqual([d["status"] for d in after["decisions"]], ["current", "replaced"])

            other = next(q for q in snap["questions"] if q["kind"] == "pdf_low_coverage")
            entry, _ = record_decision(ws, other, dismiss=True)
            self.assertTrue(entry["dismissed"])
            self.assertEqual(build_snapshot(ws, now=NOW)["question_counts"], {"open": 5, "decided": 1, "dismissed": 1})

    def test_repeat_without_note_and_new_note_in_same_second(self):
        # Found by the series simulation: a repeat without the note was appended with the same decision_id.
        with TempWorkspace() as root:
            ws = Workspace.open(root)
            q = next(q for q in build_snapshot(ws, now=NOW)["questions"] if q["kind"] == "vectorpdf_revision_mismatch")
            at = "2026-12-11T09:00:00Z"
            first, _ = record_decision(ws, q, value="C", note="sim: checked", at=at)
            same, appended = record_decision(ws, q, value="C", at=at)
            self.assertFalse(appended)
            self.assertEqual(same["decision_id"], first["decision_id"])
            renote, appended = record_decision(ws, q, value="C", note="checked again", at=at)
            self.assertTrue(appended)
            self.assertNotEqual(renote["decision_id"], first["decision_id"])
            self.assertEqual(renote["supersedes"], first["decision_id"])
            statuses = [d["status"] for d in build_snapshot(ws, now=NOW)["decisions"]]
            self.assertEqual(statuses, ["current", "replaced"])

    def test_refusals(self):
        with TempWorkspace() as root:
            ws = Workspace.open(root)
            q = build_snapshot(ws, now=NOW)["questions"][0]
            for kwargs in (
                {},
                {"value": "x", "dismiss": True},
                {"value": "custom"},
                {"value": " "},
                {"value": "B", "note": "ask someone@example.org"},
                {"value": "B", "note": "see /Users/username/file"},
            ):
                with self.assertRaises(ValueError, msg=kwargs):
                    record_decision(ws, q, **kwargs)
            self.assertFalse((root / "_orchestrator" / "decisions.jsonl").exists())

    def test_source_change_supersedes(self):
        with TempWorkspace() as root:
            ws = Workspace.open(root)
            q = next(q for q in build_snapshot(ws, now=NOW)["questions"] if q["kind"] == "vectorpdf_revision_mismatch")
            record_decision(ws, q, value="B")
            # The drawing is converted again and now names revision D in its title block.
            path = root / "vectorpdf_out" / "GR_IndexC.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["pages"][0]["plankopf"]["fields"]["revision"] = "D"
            path.write_text(json.dumps(data), encoding="utf-8")
            snap = build_snapshot(ws, now=NOW)
            new = next(x for x in snap["questions"] if x["kind"] == "vectorpdf_revision_mismatch")
            self.assertNotEqual(new["id"], q["id"])
            self.assertEqual(new["state"], "open")
            self.assertEqual(snap["decisions"][0]["status"], "superseded")


class SnapshotTest(unittest.TestCase):
    def test_deterministic_and_history_only_on_change(self):
        with TempWorkspace() as root:
            ws = Workspace.open(root)
            a = build_snapshot(ws, now=NOW)
            self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(build_snapshot(ws, now=NOW), sort_keys=True))
            self.assertEqual(a["schema"], "haparchida.monitor/1")
            self.assertEqual(a["workspace"], "PRJ01")
            self.assertNotIn(str(root), json.dumps(a))  # no absolute paths in the snapshot
            self.assertTrue(record_history(ws, a))
            self.assertFalse(record_history(ws, build_snapshot(ws, now="2026-12-11T10:00:00Z")))
            q = a["questions"][0]
            record_decision(ws, q, dismiss=True)
            self.assertTrue(record_history(ws, build_snapshot(ws, now="2026-12-11T11:00:00Z")))
            hist = build_snapshot(ws, now=NOW)["history"]
            self.assertEqual([h["open"] for h in hist], [7, 6])


class DashboardTest(unittest.TestCase):
    def test_file_and_app_modes(self):
        with TempWorkspace(mail_subject="</script><img src=x onerror=alert(1)>") as root:
            snap = build_snapshot(Workspace.open(root), now=NOW)
        html = render_file(snap)
        self.assertNotIn("/*__HAPARCHIDA_DATA__*/", html)
        self.assertEqual(html.count("</script>"), 2)  # the data cannot close its script element
        data = re.search(r'<script id="haparchida-data" type="application/json">(.*?)</script>', html, re.S).group(1)
        self.assertEqual(json.loads(data)["questions"], snap["questions"])
        app = render_app()
        self.assertIn('type="application/json">null</script>', app)
        self.assertNotIn("<img", html)  # the injected subject stays inert data
        for page in (html, app):
            urls = set(re.findall(r"\b(?:https?|wss?|ftp)://[^\s\"'<>)]+", page))
            self.assertEqual(urls, {"http://www.w3.org/2000/svg"})  # SVG namespace only, never fetched
        self.assertNotRegex(app, r"<(?:link|iframe|img)\b|\bsrc=|@import|fetch\(|XMLHttpRequest")


class RunTest(unittest.TestCase):
    def test_plan_refusals(self):
        with TempWorkspace() as root:
            ws = Workspace.open(root)
            (root / "raw" / "model.ifc").write_text("ISO-10303-21;", encoding="utf-8")
            cases = [
                ("outlook-markdown", ["raw/mail"], "manual Outlook macro"),
                ("nope", ["raw"], "unknown converter"),
                ("pdf-markdown", ["raw"], "not enabled"),
            ]
            with mock.patch.dict(os.environ, {"HAPARCHIDA_IFC_CMD": stub_command(root.parent)}):
                cases += [
                    ("ifc-json", ["../outside.ifc"], "leaves the project"),
                    ("ifc-json", ["raw/missing.ifc"], "not found"),
                    ("ifc-json", ["raw/mail"], "is not one of"),
                    ("ifc-json", ["raw/model.ifc", "raw/model.ifc"], "at most 1"),
                ]
                for tool, inputs, msg in cases:
                    with self.assertRaisesRegex(ValueError, msg, msg=tool):
                        runs.plan_run(ws, tool, inputs)
            settings = json.loads((root / "_orchestrator" / "agent_settings.json").read_text(encoding="utf-8"))
            settings["mcp"]["hub"] = {"allow_runs": False, "confirm": True}
            (root / "_orchestrator" / "agent_settings.json").write_text(json.dumps(settings), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "switched off"):
                runs.plan_run(Workspace.open(root), "ifc-json", ["raw/model.ifc"])

    def test_confirmed_run_is_logged(self):
        with TempWorkspace() as root:
            (root / "raw" / "model.ifc").write_text("ISO-10303-21;", encoding="utf-8")
            with mock.patch.dict(os.environ, {"HAPARCHIDA_IFC_CMD": stub_command(root.parent)}):
                ws = Workspace.open(root)
                plan = runs.plan_run(ws, "ifc-json", ["raw/model.ifc"])
                self.assertEqual(plan["argv"][-6:], ["--output", "ifc_out/model", "--profile", "all", "--geometry", "none"])
                entry = runs.start_run(ws, plan, wait=True)
            self.assertRegex(entry["run_id"], r"^R-[0-9a-f]{12}$")
            run = runs.get_run(ws, entry["run_id"])
            self.assertEqual(run["status"], "finished")
            self.assertEqual(run["exit_code"], 0)
            self.assertTrue((root / "ifc_out" / "model" / "stub_ran.txt").is_file())  # one folder per model
            log = (root / run["log"]).read_text(encoding="utf-8")
            self.assertIn("stub converter wrote ifc_out/model", log)
            self.assertNotIn(str(root), log)
            self.assertEqual(len((root / "_orchestrator" / "runs.jsonl").read_text().splitlines()), 2)
            self.assertEqual(build_snapshot(ws, now=NOW)["hub"]["runs"][0]["run_id"], entry["run_id"])


class CliAndHookTest(unittest.TestCase):
    def test_monitor_questions_decide(self):
        with TempWorkspace() as root:
            code, out = cli("monitor", "--project", str(root))
            self.assertEqual(code, 0, out)
            self.assertIn("7 open question(s)", out)
            code, out = cli("questions", "--project", str(root), "--json")
            qs = json.loads(out)
            qid = next(q["id"] for q in qs if q["kind"] == "cde_discrepancy")
            code, out = cli("decide", qid, "--project", str(root), "--value", "Shared (Shared S3)", "--note", "checked")
            self.assertEqual(code, 0, out)
            self.assertIn("recorded D-", out)
            code, out = cli("decide", qid, "--project", str(root), "--value", "Shared (Shared S3)", "--note", "checked")
            self.assertIn("already recorded", out)
            code, out = cli("decide", "Q-00000000", "--project", str(root), "--dismiss")
            self.assertEqual(code, 2)
            code, out = cli("decide", qid, "--project", str(root), "--value", "x", "--note", "mail a@b.org")
            self.assertEqual(code, 2)
            self.assertIn("email address", out)
            html = root / "_orchestrator" / "inspector.html"
            code, out = cli("monitor", "--project", str(root), "--html", str(html))
            self.assertEqual(code, 0, out)
            self.assertIn("haparchida.monitor/1", html.read_text(encoding="utf-8"))
            code, out = cli("questions", "--project", str(root))
            self.assertNotIn(qid, out)
            self.assertEqual(len(json.loads(cli("monitor", "--project", str(root), "--json")[1])["history"]), 2)

    def test_session_briefing_counts_open_questions(self):
        with TempWorkspace() as root:
            res = evaluate_session_start(root)
        self.assertEqual(res["workspace"]["open_question_count"], 7)
        self.assertIn("7 open question(s)", res["reason"])

    def test_mcp_command_without_the_extra(self):
        with TempWorkspace() as root, mock.patch.dict("sys.modules", {"aec_orchestrator.mcp_server": None}):
            code, out = cli("mcp", "--project", str(root))
        self.assertEqual(code, 2)
        self.assertIn("[mcp]", out)


class KitTest(unittest.TestCase):
    def test_inspector_parts_validate(self):
        self.assertEqual(validate_inspector_parts(), [])
        self.assertEqual(validate_agent_kit(), [])
        recipes = runs.load_recipes()["runs"]
        self.assertNotIn("outlook-markdown", recipes)
        self.assertTrue((AGENT_KIT_DIR / "skills" / "orchestrator-monitor" / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
