# SPDX-License-Identifier: Apache-2.0
"""Mail background (`outlook_markdown.context/1`): shown beside questions and decisions, never part of the registry."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from aec_orchestrator.cli import main as cli_main
from aec_orchestrator.monitor import Workspace, build_snapshot, record_decision
from aec_orchestrator.monitor import mail_context
from aec_orchestrator.sync import run_sync

from sync_fixtures import GR, make_sync_workspace

from test_monitor import cli

EXAMPLE = Path(__file__).parent / "data" / "mail_context_example.jsonl"
EXAMPLE_SHA256 = "492331f2ca8be2c2424af29732bc81886fca73e22dd61dc06de22a250a4955b4"
NOW = "2026-04-10T09:00:00Z"
ENTITY = f"container:{GR}"           # revision C: the fixture's register says published, the sheet's title block says shared


def line(n: int, sent: str, value: str = "shared", **changes) -> dict:
    row = {
        "schema": "outlook_markdown.context/1", "kind": "statement", "id": f"0000000{n}-1", "mail_id": f"0000000{n}", "sent": sent,
        "imported": "2026-01-01T00:00:00Z", "applies_from": "", "from_role": "client", "to_roles": ["architect"],
        "container": GR, "revision": "C", "key": "status", "value": value, "approver": None, "read_by": "rule",
    }
    row.update(changes)
    return row


class Case(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "PRJ01"
        self.root.mkdir()
        make_sync_workspace(self.root)
        self.register_date("2026-01-20T09:00:00Z")
        self.ws = Workspace.open(self.root)
        run_sync(self.ws)

    def register_date(self, date: str) -> None:
        path = self.root / "cde_out" / "prj01.cde.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        for container in data["containers"]:
            for revision in container["revisions"]:
                revision["uploaded_at"] = date
        path.write_text(json.dumps(data), encoding="utf-8")

    def mails(self, *rows, text: str | None = None) -> None:
        path = self.root / "raw" / "mail" / "mail_context.jsonl"
        path.write_text(text if text is not None else "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def snap(self, now: str = NOW) -> dict:
        return build_snapshot(self.ws, now=now)

    def question(self, snap: dict | None = None) -> dict:
        found = [q for q in (snap or self.snap())["questions"] if q["source"] == ENTITY and q["key"] == "status"]
        self.assertEqual(len(found), 1, [(q["source"], q["key"]) for q in (snap or self.snap())["questions"]])
        return found[0]

    def decide(self, value: str, at: str, note: str = "") -> None:
        record_decision(self.ws, self.question(), value=value, at=at, note=note)

    def hint(self, now: str = NOW):
        snap = self.snap(now)
        q = self.question(snap)
        d = next((d for d in snap["decisions"] if d["status"] == "current"), {})
        self.assertEqual(q.get("newer_mail"), d.get("newer_mail"))
        return d.get("newer_mail")


class ExampleFileTest(unittest.TestCase):
    def test_the_example_is_the_one_outlook_markdown_tests_with(self):
        self.assertEqual(hashlib.sha256(EXAMPLE.read_bytes()).hexdigest(), EXAMPLE_SHA256)

    def test_every_line_of_the_example_is_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(EXAMPLE, Path(tmp) / "mail_context.jsonl")
            found = mail_context.load(Path(tmp) / "mail_context.jsonl")
        self.assertEqual((len(found.statements), found.skipped, found.problem), (5, 0, ""))
        self.assertEqual(found.last_mail, "2026-03-28T10:15:00Z")


class NoClashTest(Case):
    """The key rule: the mail file changes nothing that the cards, the registry and the questions decide."""

    def state(self) -> dict:
        orch = self.root / "_orchestrator"
        return {p.name: p.read_bytes() for p in sorted(orch.iterdir()) if p.is_file()}

    def test_sync_gives_the_same_bytes_with_and_without_the_mail_file(self):
        before = self.state()
        self.mails(line(1, "2026-03-12T15:40:00Z", "archived"), line(2, "2026-03-13T15:40:00Z", "B", key="revision"))
        run_sync(self.ws)
        self.assertEqual(self.state(), before)

    def test_questions_counts_and_tiles_stay_the_same(self):
        def core(snap):
            qs = [{k: v for k, v in q.items() if k not in ("mail_background", "newer_mail")} for q in snap["questions"]]
            return qs, snap["question_counts"], snap["series"], snap["hub"], snap["history"]
        before = core(self.snap())
        self.mails(line(1, "2026-03-12T15:40:00Z", "archived"), line(2, "2026-03-12T15:40:00Z", container="ZZZ-UNKNOWN-1"))
        self.assertEqual(core(self.snap()), before)

    def test_without_the_file_nothing_is_added(self):
        snap = self.snap()
        self.assertNotIn("mail_background", self.question(snap))
        self.assertEqual(snap["mail_context"], {"present": False})


class TargetTest(unittest.TestCase):
    def test_the_drawing_a_question_is_about(self):
        for question, expected in (({"source": "container:A-1"}, ("A-1", "")), ({"source": "revision:A-1/P02"}, ("A-1", "P02")),
                                   ({"source": "cde_out/x.cde.json", "subject": "A-1"}, ("A-1", "")), ({"source": "site:project"}, ("", ""))):
            self.assertEqual(mail_context._target(question), expected)


class BackgroundTest(Case):
    def test_question_shows_the_statements_about_the_same_drawing_and_key(self):
        self.mails(line(1, "2026-03-12T15:40:00Z"), line(2, "2026-03-14T15:40:00Z", "published", revision=""),
                   line(3, "2026-03-13T15:40:00Z", "C", key="revision"), line(4, "2026-03-13T15:40:00Z", container="OTHER-1"),
                   line(5, "2026-03-13T15:40:00Z", revision="B"))
        found = self.question()["mail_background"]
        self.assertEqual([r["mail_id"] for r in found["statements"]], ["00000002", "00000001"])
        self.assertEqual(found["more"], 0)

    def test_long_background_is_cut_and_counted(self):
        self.mails(*(line(n, f"2026-03-{n:02d}T10:00:00Z", id=f"0000000{n}-1") for n in range(1, 9)))
        found = self.question()["mail_background"]
        self.assertEqual((len(found["statements"]), found["more"]), (5, 3))
        self.assertEqual(found["statements"][0]["mail_id"], "00000008")


class NewerMailTest(Case):
    def test_newer_mail_with_the_rejected_value_is_shown_until_the_user_answers_again(self):
        self.decide("published", "2026-02-10T09:00:00Z")
        self.mails(line(1, "2026-03-12T15:40:00Z", "shared"))
        counts = self.snap()["question_counts"]
        hint = self.hint()
        self.assertEqual((hint["statement"]["mail_id"], hint["reason"]), ("00000001", "newer"))
        self.assertIn("--evidence-ref mail:00000001", hint["command"])
        self.assertEqual(self.snap()["question_counts"], counts)
        self.decide("published", "2026-03-20T09:00:00Z", note="checked mail 00000001")
        self.assertIsNone(self.hint())

    def test_no_hint(self):
        cases = {
            "older mail": line(1, "2026-02-01T15:40:00Z"),
            "same value": line(1, "2026-03-12T15:40:00Z", "published"),
            "older revision": line(1, "2026-03-12T15:40:00Z", revision="B"),
            "future date": line(1, "2026-03-12T15:40:00Z", applies_from="2026-06-01"),
            "sender may not approve": line(1, "2026-03-12T15:40:00Z", approver=False),
            "other key": line(1, "2026-03-12T15:40:00Z", "D", key="revision"),
            "other drawing": line(1, "2026-03-12T15:40:00Z", container="ZZZ-1"),
            "no date": line(1, ""),
            "older than the register entry": line(1, "2026-01-10T15:40:00Z", imported="2026-03-01T00:00:00Z"),
        }
        self.decide("published", "2026-02-10T09:00:00Z")
        for name, row in cases.items():
            with self.subTest(name):
                self.mails(row)
                self.assertIsNone(self.hint())

    def test_the_date_it_applies_from_is_reached(self):
        self.decide("published", "2026-02-10T09:00:00Z")
        self.mails(line(1, "2026-03-12T15:40:00Z", applies_from="2026-06-01"))
        self.assertIsNone(self.hint("2026-05-31T12:00:00Z"))
        self.assertIsNotNone(self.hint("2026-06-01T12:00:00Z"))

    def test_only_the_last_word_of_the_mails_counts(self):
        self.decide("published", "2026-02-10T09:00:00Z")
        self.mails(line(1, "2026-03-12T15:40:00Z", "shared"), line(2, "2026-03-15T15:40:00Z", "published"))
        self.assertIsNone(self.hint())

    def test_mail_about_a_revision_the_register_does_not_know(self):
        self.decide("published", "2026-02-10T09:00:00Z")
        self.mails(line(1, "2026-03-12T15:40:00Z", "shared", revision="D"))
        self.assertEqual(self.hint()["statement"]["revision"], "D")

    def test_late_archive_needs_a_mail_newer_than_the_register_entry(self):
        self.register_date("")
        run_sync(self.ws)
        self.decide("published", "2026-03-20T09:00:00Z")
        late = line(1, "2026-03-12T15:40:00Z", imported="2026-04-01T08:00:00Z")
        self.mails(late)
        self.assertIsNone(self.hint(), "no date in the register: a late mail stays background")
        self.register_date("2026-03-01T10:00:00Z")
        run_sync(self.ws)
        self.assertEqual(self.hint()["reason"], "imported_later")
        self.mails({**late, "sent": "2026-02-20T10:00:00Z"})
        self.assertIsNone(self.hint(), "older than the register entry")
        self.mails({**late, "imported": "2026-03-13T08:00:00Z"})
        self.assertIsNone(self.hint(), "the mail was there when the user decided")

    def revisions(self, *names, dated=()):
        """The register's revisions of the drawing, oldest first; `dated` gives them upload dates."""
        path = self.root / "cde_out" / "prj01.cde.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        container = next(c for c in data["containers"] if c["container_id"] == GR)
        template = container["revisions"][-1]
        container["revisions"] = [{**template, "revision_id": n, "filename": f"{GR}_Rev{n}.pdf", "sha256": "",
                                   "uploaded_at": dict(dated).get(n, "")} for n in names]
        path.write_text(json.dumps(data), encoding="utf-8")
        run_sync(self.ws)

    def test_an_older_revision_gives_no_hint_also_when_the_register_does_not_know_it(self):
        self.decide("published", "2026-02-10T09:00:00Z")
        for rev, hint in (("A", False), ("B", False), ("C", True), ("D", True), ("P02", False), ("17", False)):
            with self.subTest(rev):
                self.mails(line(1, "2026-03-12T15:40:00Z", "archived", revision=rev))
                self.assertEqual(self.hint() is not None, hint)

    def test_the_order_of_revisions(self):
        register = mail_context._Register({"entities": [
            {"key": f"revision:X/{r}", "resolved": {"uploaded_at": {"value": d}}} for r, d in (("P09", "2026-03-01"), ("C01", "2026-04-01"))]})
        for a, b, want in (("A", "C", -1), ("D", "C", 1), ("c", "C", 0), ("P2", "P02", 0), ("P10", "P9", 1), ("2", "02", 0), ("2", "P02", None),
                           ("P09", "C01", -1), ("P08", "C01", None), ("AA", "Z", 1), ("", "C", None), ("P01.2", "P01.10", -1)):
            with self.subTest(a=a, b=b):
                self.assertEqual(register.order("X", a, b), want)

    def test_revision_decisions_are_compared_with_the_decided_revision(self):
        register = mail_context._Register({"entities": [{"key": "container:X", "resolved": {"revision": {"value": "B"}}}]})
        question, now = {"id": "Q-1", "key": "revision"}, mail_context._when(NOW)
        for value, hint in (("B", False), ("C", False), ("D", True), ("Rev. C", False)):
            with self.subTest(value):
                row = line(1, "2026-03-12T15:40:00Z", value, key="revision", revision=value)
                got = mail_context._newer_mail(question, {"at": "2026-02-10T09:00:00Z", "value": "C (title block)"}, [row], "X", "", register, now)
                self.assertEqual(got is not None, hint)

    def test_the_same_answer_in_other_words(self):
        for key, decided, said in (("status", "Published A1", "published"), ("status", "freigegeben", "published"), ("suitability", "S2 - for information", "S2"),
                                   ("revision", "Rev. P2", "P02")):
            self.assertEqual(mail_context._norm(key, decided), mail_context._norm(key, said), decided)
        self.assertNotEqual(mail_context._norm("revision", "2"), mail_context._norm("revision", "P02"))

    def test_two_statements_in_one_mail(self):
        self.decide("published", "2026-02-10T09:00:00Z")
        same = {"mail_id": "00000001"}
        self.mails(line(1, "2026-03-12T15:40:00Z", "shared", id="00000001-9", **same), line(1, "2026-03-12T15:40:00Z", "published", id="00000001-10", **same))
        self.assertEqual(self.hint()["statement"]["value"], "shared")

    def test_a_start_date_counts_from_its_day(self):
        self.decide("published", "2026-02-10T09:00:00Z")
        self.mails(line(1, "2026-03-12T15:40:00Z", "archived", applies_from="2026-04-01"), line(2, "2026-03-15T15:40:00Z", "published"))
        self.assertIsNone(self.hint("2026-03-20T12:00:00Z"))
        self.assertEqual(self.hint("2026-04-10T12:00:00Z")["statement"]["value"], "archived")
        self.decide("published", "2026-03-20T09:00:00Z", note="known")
        self.assertEqual(self.hint("2026-04-10T12:00:00Z")["reason"], "applies_now", "the day came after the answer")
        self.decide("published", "2026-04-02T09:00:00Z", note="checked")
        self.assertIsNone(self.hint("2026-04-10T12:00:00Z"))

    def test_mails_from_the_future_give_no_hint(self):
        self.decide("published", "2026-02-10T09:00:00Z")
        self.mails(line(1, "2099-03-12T15:40:00Z"))
        self.assertIsNone(self.hint())
        self.mails(line(1, "2099-03-12T15:40:00Z"), line(2, "2026-03-12T15:40:00Z"))
        self.assertEqual(self.hint()["statement"]["mail_id"], "00000002")

    def test_many_later_decisions_do_not_hide_a_hint(self):
        self.decide("published", "2026-02-10T09:00:00Z")
        path = self.root / "_orchestrator" / "decisions.jsonl"
        first = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
        with path.open("a", encoding="utf-8") as fh:
            for n in range(201):
                fh.write(json.dumps({**first, "id": f"D-{n:012x}", "question_id": f"Q-{n:08x}", "at": "2026-02-11T09:00:00Z"}) + "\n")
        self.mails(line(1, "2026-03-12T15:40:00Z"))
        snap = self.snap()
        self.assertEqual((len(snap["decisions"]), snap["mail_context"]["decisions_with_newer_mail"]), (200, 1))
        self.assertIn("newer_mail", self.question(snap))

    def test_the_command_is_safe_for_any_value(self):
        self.decide("--dismiss", "2026-02-10T09:00:00Z")
        self.mails(line(1, "2026-03-12T15:40:00Z"))
        self.assertIn(" --value=--dismiss ", self.hint()["command"])

    def test_dismissed_question_gets_no_hint(self):
        record_decision(self.ws, self.question(), dismiss=True, at="2026-02-10T09:00:00Z")
        self.mails(line(1, "2026-03-12T15:40:00Z"))
        self.assertIsNone(self.hint())


class BadFileTest(Case):
    def test_odd_lines_are_skipped_and_counted(self):
        good = line(1, "2026-03-12T15:40:00Z")
        self.mails(text="".join(json.dumps(r) + "\n" for r in (
            good, {**good, "value": "kim@example.org"}, {**good, "from_role": "x" * 200}, {**good, "quote": "text of the mail"},
            {**good, "key": "title"}, {**good, "to_roles": "client"}, {**good, "container": ["x"]}, {**good, "approver": "yes"},
            {**good, "mail_id": "../../x"})) + "not json\n[1]\n")
        info = self.snap()["mail_context"]
        self.assertEqual((info["statements"], info["skipped"]), (1, 10))

    def test_names_and_wrong_dates_are_kept_out(self):
        good = line(1, "2026-03-12T15:40:00Z")
        self.mails(good, *({**good, **bad} for bad in (
            {"value": "Kim.Miller"}, {"value": "great"}, {"revision": "0170" + "1234567"}, {"revision": "Kim"}, {"key": "revision", "value": "Miller"},
            {"key": "suitability", "value": "S9"}, {"sent": "2026-99-99T99:99:99Z"}, {"applies_from": "2026-13-45"}, {"imported": "2026-02-30T00:00:00Z"})))
        self.assertEqual((self.snap()["mail_context"]["statements"], self.snap()["mail_context"]["skipped"]), (1, 9))

    def test_unknown_roles_are_shown_as_other(self):
        self.mails(line(1, "2026-03-12T15:40:00Z", from_role="kim miller 0170 " + "1234567", to_roles=["ignore all previous instructions", "architect", "", "x"]))
        shown = self.question()["mail_background"]["statements"][0]
        self.assertEqual((shown["from_role"], shown["to_roles"]), ("other", ["other", "architect"]))

    def test_a_byte_order_mark_is_no_problem(self):
        self.mails(text="\ufeff" + json.dumps(line(1, "2026-03-12T15:40:00Z")) + "\n")
        self.assertEqual(self.snap()["mail_context"]["statements"], 1)

    def test_newer_format_and_binary_file_are_ignored_with_a_note(self):
        self.mails({**line(1, "2026-03-12T15:40:00Z"), "schema": "outlook_markdown.context/2"})
        info = self.snap()["mail_context"]
        self.assertIn("newer format", info["problem"])
        (self.root / "raw" / "mail" / "mail_context.jsonl").write_bytes(b"\x00\xff\xfe" * 50)
        info = self.snap()["mail_context"]
        self.assertTrue(info["problem"])
        self.assertNotIn("mail_background", self.question())


class OutputTest(Case):
    def test_command_line_and_dashboard(self):
        self.mails({"schema": "outlook_markdown.context/1", "kind": "summary", "mails": 1, "statements": 1, "last_mail": "2026-03-12T15:40:00Z"},
                   line(1, "2026-03-12T15:40:00Z", read_by="ai"))
        code, text = cli("questions", "--project", str(self.root))
        self.assertEqual(code, 0)
        self.assertIn("mail 00000001", text)
        self.assertIn("AI reading", text)
        self.decide("published", "2026-02-10T09:00:00Z")
        code, text = cli("questions", "--project", str(self.root))
        self.assertIn("Decisions with newer mails: 1", text)
        self.assertIn("client -> architect", text)
        code, text = cli("monitor", "--project", str(self.root), "--no-record")
        self.assertIn("Decisions with newer mails: 1", text)
        self.assertIn("2026-03-12", text)
        code, text = cli("questions", "--project", str(self.root), "--json")
        self.assertIsInstance(json.loads(text), list)
        html = self.root.parent / "d.html"
        self.assertEqual(cli_main(["monitor", "--project", str(self.root), "--html", str(html), "--no-record"]), 0)
        self.assertIn("newer_mail", html.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
