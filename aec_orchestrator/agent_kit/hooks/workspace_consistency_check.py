# SPDX-License-Identifier: Apache-2.0
"""Neutral session_stop hook: verifies workspace cards, settings, and open conflicts before stopping."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from ...contract import card_check
from ._common import cli_context_given, emit_hook_result, read_stdin_payload
from .session_briefing import open_question_ids


def evaluate_session_stop(project_dir: Path | None = None) -> dict[str, Any]:
    """Run end-of-session consistency checks on an optional project folder."""
    from ...agent_tools import validate_settings_file

    problems: list[str] = []
    warnings: list[str] = []
    cards_checked = 0
    open_questions: list[str] = []

    if project_dir is not None:
        proj = Path(project_dir)
        if not proj.is_dir():
            problems.append(f"project directory does not exist: {proj}")
        else:
            settings_file = proj / "_orchestrator" / "agent_settings.json"
            if settings_file.is_file():
                problems.extend(f"agent_settings.json: {p}" for p in validate_settings_file(settings_file))

            for card_path in sorted(proj.rglob("*.card.json")):
                cards_checked += 1
                try:
                    data = json.loads(card_path.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    problems.append(f"{card_path.name}: {exc}")
                    continue
                for issue in card_check.validate_card(data):
                    problems.append(f"{card_path.name}: {issue}")

            open_questions = open_question_ids(proj)
            if open_questions:
                warnings.append(f"{len(open_questions)} open question(s) await human decision")

            reg_path = proj / "_orchestrator" / "registry.json"
            if reg_path.is_file():
                try:
                    reg = json.loads(reg_path.read_text(encoding="utf-8"))
                    cards = reg.get("cards", []) if isinstance(reg, dict) else None
                    if not isinstance(cards, list):
                        raise ValueError("no list of cards; run sync again")
                    stale = [c.get("card_id", "unknown") for c in cards if isinstance(c, dict) and c.get("state") == "stale"]
                    if stale:
                        warnings.append(f"{len(stale)} stale card(s) in registry.json need re-conversion or sync")
                except (OSError, ValueError) as exc:
                    problems.append(f"registry.json: {exc}")

    if problems:
        return {
            "event": "session_stop",
            "decision": "deny",
            "rule_id": "HAP-STOP-ISSUES",
            "reason": f"{len(problems)} blocking workspace issue(s) found before session stop",
            "cards_checked": cards_checked,
            "open_questions": open_questions,
            "warnings": warnings,
            "problems": problems,
        }

    return {
        "event": "session_stop",
        "decision": "allow",
        "rule_id": "HAP-STOP-OK",
        "reason": f"workspace consistent ({cards_checked} card(s) checked, {len(warnings)} advisory warning(s))",
        "cards_checked": cards_checked,
        "open_questions": open_questions,
        "warnings": warnings,
        "problems": [],
    }


def _self_test() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        proj = Path(tmp)
        (proj / "_orchestrator").mkdir()
        (proj / "raw" / "mail").mkdir(parents=True)
        (proj / "raw" / "mail" / "note.md").write_text('---\nsubject: "Plan C"\n---\n\nbody\n', encoding="utf-8")
        cde = {"schema": "cde.project/1", "project_id": "PRJ01", "containers": [], "discrepancies": [
            {"discrepancy_id": "d1", "container_id": "PRJ01-X", "field_name": "sha256", "cde_value": "a", "other_value": "b"}]}
        (proj / "cde_out").mkdir()
        (proj / "cde_out" / "prj01.cde.json").write_text(json.dumps(cde), encoding="utf-8")
        r1 = evaluate_session_stop(proj)
        assert r1["decision"] == "allow", r1
        assert r1["open_questions"] and all(q.startswith("Q-") for q in r1["open_questions"]), r1
        assert len(r1["warnings"]) == 1, r1

        (proj / "bad.card.json").write_text('{"schema": "bad"}', encoding="utf-8")
        r2 = evaluate_session_stop(proj)
        assert r2["decision"] == "deny" and r2["problems"], r2

    print("OK workspace_consistency_check self-test passed (2 checks)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="haparchida neutral session_stop consistency hook.")
    parser.add_argument("--project", type=Path, default=None, help="Optional project directory.")
    parser.add_argument("--text", action="store_true", help="Print human-readable single-line summary.")
    parser.add_argument("--self-test", action="store_true", help="Run built-in self-test.")
    args = parser.parse_args(argv)

    if args.self_test:
        return _self_test()

    payload = read_stdin_payload(cli_mode=cli_context_given(args))
    proj = args.project
    if proj is None and payload.get("project"):
        proj = Path(str(payload["project"]))
    result = evaluate_session_stop(proj)
    return emit_hook_result(result, as_json=not args.text)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
