# SPDX-License-Identifier: Apache-2.0
"""Regression tests for the pre-release code audit fixes (2026-12-15).

1. Kit: personal/absolute paths are found anywhere in a card string; bad SOURCE_DATE_EPOCH gives a clear error.
2. Sync: a decision on an AI pending proposal survives a sync without --llm.
3. Workspace: orchestrator_dir must stay inside the project.
4. Hooks: a payload on a stdin that stays open does not hang the hook.
5. Bench: the benchmark spec ships inside the package.
6. Sync: an AI proposal that passed the checks stays at confidence low until the user approves it.
7. Kit: an actor hash is produced only with an explicit project salt.
8. Local AI: the room candidates are the rooms that fit best, not the first ones in the registry.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from card_examples import all_cards, mutated
from aec_orchestrator.adapters import cde as cde_adapter
from aec_orchestrator.adjudicate.tasks import build_tasks
from aec_orchestrator.agent_kit.hooks import _common
from aec_orchestrator.bench import build_golden_workspace, golden
from aec_orchestrator.contract import card_check
from aec_orchestrator.export import _space_scope_and_level, _storey_scope_and_level
from aec_orchestrator.monitor import Workspace, record_decision
from aec_orchestrator.sync import load_registry, run_sync

REPO_ROOT = Path(__file__).resolve().parents[1]


def _with_raw(text: str) -> dict:
    """The vectorpdf example card with `text` as the raw value of its doc revision claim."""

    def fn(card):
        for subject in card["subjects"]:
            if subject["ref"] == "doc":
                for claim in subject["claims"]:
                    if claim["key"] == "revision":
                        claim["raw"] = text
                        return
        raise KeyError("doc revision claim")

    return mutated(all_cards()["vectorpdf"], fn)


class CardPathCheckTest(unittest.TestCase):
    BLOCKED = [
        "Page 2: see /Users/alice/plan.pdf",
        "see C:\\Users\\alice\\x.pdf",
        "export D:/exports/plan.pdf",
        "on \\\\fileserver\\projects\\plan.pdf",
        "link file:///srv/plan.pdf",
        "was at ~/Desktop/plan.pdf",
        "mounted at /Volumes/Example/plan.pdf",
        "(/home/username/plan.pdf)",
        "data in /mnt/share/plan.pdf",
        "temp /private/var/folders/x.pdf",
    ]
    ALLOWED = [
        "https://example.org/Users/guide/plan.pdf",
        "see http://127.0.0.1:1234/v1 for the model",
        "sheets/plan.pdf",
        "../shared/plan.pdf",
        "drawings/home/plan.pdf",
        "Scale 1:100, Rev C01",
        "profile:/default",
    ]

    def test_paths_inside_text_are_refused(self):
        for text in self.BLOCKED:
            with self.subTest(text=text):
                problems = card_check.validate_card(_with_raw(text))
                self.assertTrue(any("absolute paths" in p for p in problems), problems)

    def test_urls_and_relative_paths_stay_allowed(self):
        for text in self.ALLOWED:
            with self.subTest(text=text):
                self.assertEqual(card_check.validate_card(_with_raw(text)), [])

    def test_redaction_never_leaves_folder_or_user_names(self) -> None:
        cases = {
            "/Users/username/My Drive/Project Alpha/Plan A.pdf": "Plan A.pdf",
            "C:\\Users\\username\\Program Files\\Alpha\\Plan A.pdf": "Plan A.pdf",
            "Datei: C:\\Daten\\Ablage - Buero X\\Haus Y\\EG.dwg": "Datei: EG.dwg",
            "saved in /Users/username/": "saved in [redacted-path]",
            "saved in /Users/jane.doe": "saved in [redacted-path]",
            "see /Volumes/Example/Client Name": "see [redacted-path]",
            "see https://example.org/home/a.pdf": "see https://example.org/home/a.pdf",
            "Raum 1/2, M 1:100": "Raum 1/2, M 1:100",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(card_check.redact_local_paths(text), expected)
        for text in ("see (~/plans/a.pdf)", "Pfad:~/a.pdf", '"~/a.pdf"', "[~/a.pdf]", "file:/relative/a.pdf", "FILE:/x"):
            with self.subTest(text=text):
                self.assertTrue(card_check.has_local_path(text))
                self.assertFalse(card_check.has_local_path(card_check.redact_local_paths(text)))


class SourceDateEpochTest(unittest.TestCase):
    def _resolve(self, value: str, explicit: str | None = None) -> str:
        with mock.patch.dict(os.environ, {"SOURCE_DATE_EPOCH": value}):
            return card_check.resolve_generated_at(explicit)

    def test_bad_values_give_a_clear_value_error(self):
        for value in ("abc", "-5", "1.5", "99999999999999999999", "9" * 5000):
            with self.subTest(value=value[:30]):
                with self.assertRaisesRegex(ValueError, "SOURCE_DATE_EPOCH"):
                    self._resolve(value)

    def test_valid_empty_and_explicit_values(self):
        self.assertEqual(self._resolve("1765022400"), "2025-12-06T12:00:00Z")
        self.assertRegex(self._resolve("  "), r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertEqual(self._resolve("abc", explicit="2026-12-06"), "2026-12-06T00:00:00Z")


class PendingDecisionSurvivesPlainSyncTest(unittest.TestCase):
    @staticmethod
    def _pending_llm(_system: str, user: dict) -> dict:
        # A candidate with verbatim evidence but an ungrounded number: always "proposed_pending".
        return {
            "model": "mock-local",
            "response": {
                "proposed_value": user["candidates"][0],
                "evidence_quote": user["context_text"].splitlines()[0][:40],
                "rationale": "Ceiling height 987.65 m fits this candidate.",
            },
        }

    def test_decision_on_pending_proposal_survives_sync_without_llm(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "gld"
            build_golden_workspace(root)
            run_sync(root, generated_at="2026-11-18T12:00:00Z", llm="lmstudio", llm_call=self._pending_llm,
                     llm_model="mock-local")
            ws = Workspace.open(root)
            pending = [q for q in load_registry(ws)["open_questions"]
                       if q["kind"] == "pending_proposal" and q["state"] == "open"]
            self.assertTrue(pending, "precondition: the AI sync must leave a pending proposal question")
            question = pending[0]
            value = question["values"][0]["value"]
            entry, appended = record_decision(ws, question, value=value, at="2026-11-18T12:05:00Z")
            self.assertTrue(appended)

            run_sync(root, generated_at="2026-11-18T12:10:00Z")  # plain sync, no --llm
            registry = load_registry(ws)
            entity = next(e for e in registry["entities"] if e["key"] == question["subject"])
            slot = entity["resolved"][question["key"]]
            self.assertEqual(slot["state"], "decided")
            self.assertEqual(slot["value"], value)
            self.assertEqual(slot["decision_id"], entry["decision_id"])
            after = next(q for q in registry["open_questions"] if q["id"] == question["id"])
            self.assertEqual(after["state"], "decided")
            self.assertEqual(after["decision"]["decision_id"], entry["decision_id"])


class VerifiedProposalNeedsApprovalTest(unittest.TestCase):
    """A proposal that passes every check still waits for the user at confidence "low"."""

    @staticmethod
    def _verified_llm(_system: str, user: dict) -> dict:
        # Room 1.09 has the same number and area in the drawing and the model, so every check passes.
        number = "/" + user["target"].rsplit("/", 1)[-1]
        same = [c for c in user["candidates"] if c.endswith(number)]
        return {
            "model": "mock-local",
            "response": {
                "proposed_value": (same or user["candidates"])[0],
                "evidence_quote": user["context_text"].splitlines()[0][:40],
                "rationale": "Same room in both sources.",
            },
        }

    def _synced(self, tmp: str):
        """(workspace, question, entity key, claim key) of one verified proposal after an AI sync."""
        root = Path(tmp) / "gld"
        build_golden_workspace(root)
        run_sync(root, generated_at="2026-11-18T12:00:00Z", llm="lmstudio", llm_call=self._verified_llm,
                 llm_model="mock-local")
        ws = Workspace.open(root)
        registry = load_registry(ws)
        self.assertEqual(card_check.validate_context(registry), [])
        found = [(e["key"], k, slot) for e in registry["entities"] for k, slot in e["resolved"].items()
                 if slot["state"] == "proposed_verified"]
        self.assertTrue(found, "precondition: the AI sync must leave a verified proposal")
        for _entity, _key, slot in found:
            self.assertEqual(slot["confidence"], "low")
        entity_key, key, slot = found[0]
        question = next(q for q in registry["open_questions"] if q["id"] == slot["question_id"])
        self.assertEqual((question["kind"], question["severity"], question["state"]),
                         ("pending_proposal", "info", "open"))
        self.assertIn("passed all deterministic checks", question["text"])
        self.assertIn("dismiss", {o["value"] for o in question["options"]})
        return ws, question, entity_key, key

    def _after_plain_sync(self, ws, question, entity_key):
        run_sync(ws, generated_at="2026-11-18T12:10:00Z")
        registry = load_registry(ws)
        entity = next(e for e in registry["entities"] if e["key"] == entity_key)
        return entity["resolved"], next(q for q in registry["open_questions"] if q["id"] == question["id"])

    def test_verified_proposal_stays_low_without_a_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws, question, entity_key, key = self._synced(tmp)
            resolved, after = self._after_plain_sync(ws, question, entity_key)
            self.assertEqual((resolved[key]["state"], resolved[key]["confidence"]), ("proposed_verified", "low"))
            self.assertEqual(after["state"], "open")

    def test_approval_moves_the_value_to_confirmed_confidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws, question, entity_key, key = self._synced(tmp)
            value = question["values"][0]["value"]
            record_decision(ws, question, value=value, at="2026-11-18T12:05:00Z")
            resolved, after = self._after_plain_sync(ws, question, entity_key)
            self.assertEqual((resolved[key]["value"], resolved[key]["state"], resolved[key]["confidence"]),
                             (value, "decided", "exact"))
            self.assertEqual(after["state"], "decided")

    def test_dismissal_removes_the_value_from_resolved(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws, question, entity_key, key = self._synced(tmp)
            record_decision(ws, question, dismiss=True, at="2026-11-18T12:05:00Z")
            resolved, after = self._after_plain_sync(ws, question, entity_key)
            self.assertNotIn(key, resolved)
            self.assertEqual(after["state"], "dismissed")


class ActorHashNeedsExplicitSaltTest(unittest.TestCase):
    def test_helper_returns_none_without_an_explicit_salt(self):
        self.assertIsNone(card_check.pseudonymize_actor("Jane Doe", "task_team"))
        for salt in (None, "", "   "):
            with self.subTest(salt=salt):
                self.assertIsNone(card_check.pseudonymize_actor("Jane Doe", "task_team", salt=salt))
        first = card_check.pseudonymize_actor("Jane Doe", "task_team", salt="project-a")
        self.assertRegex(first, r"^role:task_team#[0-9a-f]{12}$")
        self.assertNotEqual(first, card_check.pseudonymize_actor("Jane Doe", "task_team", salt="project-b"))

    def _claims(self, salt: str | None) -> dict[str, set[str]]:
        """Claim keys per subject type of the hub's CDE card for the golden project."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "gld"
            build_golden_workspace(root)
            if salt is not None:
                path = root / "_orchestrator" / "project_profile.json"
                profile = json.loads(path.read_text(encoding="utf-8"))
                profile["provenance_salt"] = salt
                path.write_text(json.dumps(profile), encoding="utf-8")
            (card, _path), = cde_adapter.build(Workspace.open(root))
        self.assertEqual(card_check.validate_card(card), [])
        keys: dict[str, set[str]] = {}
        for subject in card["subjects"]:
            keys.setdefault(subject["type"], set()).update(c["key"] for c in subject["claims"])
        return keys

    def test_cards_keep_only_the_role_without_a_project_salt(self):
        for salt in (None, ""):
            with self.subTest(salt=salt):
                keys = self._claims(salt)
                for subject_type in ("revision", "issue"):
                    self.assertNotIn("provenance.actor_hash", keys[subject_type])
                self.assertIn("provenance.contractual_role", keys["revision"])
                self.assertIn("issue.assigned_role", keys["issue"])

    def test_cards_carry_the_hash_with_a_project_salt(self):
        keys = self._claims("my-own-project-salt")
        self.assertIn("provenance.actor_hash", keys["revision"])
        self.assertIn("provenance.actor_hash", keys["issue"])


class ExportIgnoresUnapprovedProposalsTest(unittest.TestCase):
    """An AI proposal places a storey or a space in the export only after the user approved it."""

    def test_level_code_needs_approval(self):
        for etype, scope in (("storey", _storey_scope_and_level), ("space", _space_scope_and_level)):
            for state, expected in (("proposed_verified", None), ("proposed_pending", None), ("decided", "01")):
                ent = {"key": f"{etype}:gid:abc", "type": etype,
                       "resolved": {"level_code": {"value": "01", "state": state}}}
                with self.subTest(etype=etype, state=state):
                    self.assertEqual(scope(ent)[1], expected)


class OrchestratorDirGuardTest(unittest.TestCase):
    def _workspace(self, tmp: str, orchestrator_dir) -> Path:
        root = Path(tmp) / "project"
        (root / "_orchestrator").mkdir(parents=True)
        settings = {"workspace_layout": {"orchestrator_dir": orchestrator_dir}}
        (root / "_orchestrator" / "agent_settings.json").write_text(json.dumps(settings), encoding="utf-8")
        return root

    def test_escape_and_absolute_paths_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            for bad in ("../ESCAPED", str(Path(tmp) / "ABSOLUTE"), "C:\\x", "a/../../ESCAPED", ""):
                with self.subTest(value=bad):
                    root = self._workspace(tempfile.mkdtemp(dir=tmp), bad)
                    ws = Workspace.open(root)
                    with self.assertRaisesRegex(ValueError, "orchestrator_dir"):
                        _ = ws.orchestrator_dir
                    with self.assertRaises(ValueError):
                        run_sync(root, generated_at="2026-11-18T12:00:00Z")
                    self.assertFalse((root.parent / "ESCAPED").exists())
            self.assertFalse((Path(tmp) / "ABSOLUTE").exists())
            self.assertFalse((Path(tmp) / "ESCAPED").exists())

    def test_inside_paths_still_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._workspace(tmp, "hub/state")
            ws = Workspace.open(root)
            self.assertEqual(ws.orchestrator_dir, root.resolve() / "hub" / "state")


class HookStdinDeadlineTest(unittest.TestCase):
    def _read_from_open_pipe(self, payload: str):
        """Call read_stdin_payload() with `payload` on a pipe whose write end stays open."""
        r, w = os.pipe()
        os.write(w, payload.encode("utf-8"))
        stdin = os.fdopen(r, "r", encoding="utf-8")
        start = time.monotonic()
        try:
            with mock.patch.object(sys, "stdin", stdin), mock.patch.dict(os.environ, {_common.STDIN_WAIT_ENV: "0.5"}):
                try:
                    result = _common.read_stdin_payload()
                except ValueError as exc:
                    result = exc
        finally:
            os.close(w)
            stdin.close()
        return result, time.monotonic() - start

    def test_complete_payload_returns_without_end_of_file(self):
        result, elapsed = self._read_from_open_pipe(json.dumps({"action": "read", "path": "a.txt"}))
        self.assertEqual(result, {"action": "read", "path": "a.txt"})
        self.assertLess(elapsed, 5)

    def test_partial_payload_is_given_up_with_a_clear_error(self):
        result, elapsed = self._read_from_open_pipe('{"action": ')
        self.assertIsInstance(result, ValueError)
        self.assertIn("invalid JSON payload", str(result))
        self.assertLess(elapsed, _common.STDIN_READ_MAX_SECONDS + 5)

    def test_hook_process_finishes_when_runtime_keeps_stdin_open(self):
        env = dict(os.environ, PYTHONPATH=str(REPO_ROOT), PYTHONDONTWRITEBYTECODE="1")
        proc = subprocess.Popen([sys.executable, "-m", "aec_orchestrator", "agent", "hook", "pre-action"],
                                cwd=str(REPO_ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=env, text=True)
        try:
            proc.stdin.write(json.dumps({"action": "http_request", "url": "https://remote.invalid/v1"}))
            proc.stdin.flush()  # payload written, stdin left open
            deadline = time.monotonic() + 20
            while proc.poll() is None and time.monotonic() < deadline:
                time.sleep(0.1)
            self.assertIsNotNone(proc.poll(), "hook hung on a payload with an open stdin")
            self.assertEqual(json.loads(proc.stdout.read())["decision"], "deny")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdin.close()
            proc.stdout.close()
            proc.stderr.close()


class BenchSpecPackagedTest(unittest.TestCase):
    def test_spec_lives_in_the_package(self):
        self.assertEqual(golden.SPEC_PATH.parent, Path(golden.__file__).resolve().parent)
        spec = golden.load_spec()
        self.assertEqual(spec["benchmark_id"], "GLD01_EU")
        self.assertEqual(len(spec["expected_links"]), 4)
        self.assertEqual(len(spec["injected_errors"]), 10)

    def test_spec_is_package_data(self):
        text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('"bench/*.json"', text)

    def test_repository_copy_matches_packaged_spec(self):
        repo_copy = REPO_ROOT / "benchmarks" / "golden" / "spec_v1.json"
        if not repo_copy.is_file():
            self.skipTest("no repository copy (installed package)")
        self.assertEqual(json.loads(repo_copy.read_text(encoding="utf-8")), golden.load_spec())

    def test_missing_spec_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(golden, "SPEC_PATH", Path(tmp) / "spec_v1.json"):
                with self.assertRaisesRegex(ValueError, "benchmark spec not found"):
                    golden.load_spec()


class RoomMatchCandidatesTest(unittest.TestCase):
    """Local AI can only pick a listed candidate, so the list must hold the rooms that fit, on any level."""

    @staticmethod
    def _space(key: str, number: str, area: float, guid: str | None = None) -> dict:
        res = {"space.number": {"value": number}, "space.area_m2": {"value": area}}
        if guid:
            res["space.global_id"] = {"value": guid}
        return {"key": key, "type": "space", "resolved": res}

    def test_same_number_comes_first_even_after_many_other_rooms(self):
        rooms = [self._space(f"space:00/A{i:03d}", f"A{i:03d}", 10.0 + i, f"g{i}") for i in range(30)]
        rooms.append(self._space("space:01/B204", "B204", 5.4, "gx"))
        tasks = build_tasks({"entities": rooms + [self._space("space:02/B204", "B204", 5.44)]})
        task = next(t for t in tasks if t["task"] == "match_room_to_space")
        self.assertEqual(task["candidates"][0], "space:01/B204")
        self.assertEqual(len(task["candidates"]), 15)
        self.assertIn("space:01/B204", task["context_text"])
        self.assertEqual(task["candidate_areas"]["space:01/B204"], 5.4)

    def test_nearest_area_comes_next_and_odd_areas_do_not_fail(self):
        rooms = [self._space("space:00/1", "1", 50.0, "a"), self._space("space:00/2", "2", 20.5, "b"),
                 self._space("space:00/3", "3", None, "c")]
        tasks = build_tasks({"entities": rooms + [self._space("space:01/X", "X", 20.0)]})
        task = next(t for t in tasks if t["task"] == "match_room_to_space")
        self.assertEqual(task["candidates"], ["space:00/2", "space:00/1", "space:00/3"])


if __name__ == "__main__":
    unittest.main()
