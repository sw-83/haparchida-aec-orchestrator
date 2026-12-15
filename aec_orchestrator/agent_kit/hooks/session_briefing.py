# SPDX-License-Identifier: Apache-2.0
"""Neutral session_start hook: probes haparchida tools, contract kit, and project status."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

from ...contract import card_check
from ...kit_tools import CANONICAL_KIT
from ._common import cli_context_given, emit_hook_result, read_stdin_payload

_QUESTION_RE = re.compile(r"\bQ-[0-9a-fA-F]{8}\b")

BINDING_BRIEFING = [
    "Default language is English; keep original source text verbatim in raw.",
    "Never overwrite observed claims; resolved views stay separate with full provenance.",
    "Never auto-resolve conflicts between confident sources; surface open questions to the human.",
    "Local AI is opt-in, loopback-only (127.0.0.1, ::1, localhost), temperature=0, proposals-only.",
    "Never write absolute user paths, emails, or person names into cards or _orchestrator/ files.",
    "Never hand-edit generated _orchestrator/ files or converter contract/ copies.",
]


def _monitor_open_questions(project_dir: Path) -> list[str]:
    """Open question IDs from the read-only monitor (converter outputs plus the decision log)."""
    from ...monitor.collect import Workspace, collect_series
    from ...monitor.decisions import load_decisions
    from ...monitor.questions import build_questions

    try:
        ws = Workspace.open(project_dir)
        questions = build_questions(collect_series(ws), load_decisions(ws))
    except (OSError, ValueError):
        return []
    return [q["id"] for q in questions if q["state"] == "open"]


def _aborted_runs(project_dir: Path) -> list[str]:
    """Handles of converter runs that were left `running` by a server that has stopped (read-only)."""
    from ...monitor.collect import Workspace
    from ...monitor.runs import aborted_runs, load_runs

    try:
        return [r["run_id"] for r in aborted_runs(load_runs(Workspace.open(project_dir)))]
    except (OSError, ValueError):
        return []


def evaluate_session_start(project_dir: Path | None = None) -> dict[str, Any]:
    """Build a neutral session_start briefing payload."""
    from ...agent_tools import probe_series_tools

    kit_problems = card_check.verify_kit(CANONICAL_KIT)
    tools = probe_series_tools()
    available_tools = [name for name, info in tools.items() if info["available"]]
    missing_tools = [name for name, info in tools.items() if not info["available"] and not info.get("manual")]
    manual_tools = [name for name, info in tools.items() if info.get("manual")]

    workspace_info: dict[str, Any] = {
        "project_dir": None,
        "initialized": False,
        "card_count": 0,
        "open_questions": [],
    }
    if project_dir is not None:
        proj = Path(project_dir)
        orch = proj / "_orchestrator"
        workspace_info["project_dir"] = proj.name or "."
        workspace_info["initialized"] = (orch / "agent_settings.json").is_file()
        if proj.is_dir():
            workspace_info["card_count"] = sum(1 for _ in proj.rglob("*.card.json"))
        open_ids: set[str] = set()
        status_md = orch / "_status.md"
        if status_md.is_file():
            text = status_md.read_text(encoding="utf-8", errors="replace")
            open_ids.update(_QUESTION_RE.findall(text))
        if proj.is_dir():
            open_ids.update(_monitor_open_questions(proj))
        workspace_info["open_questions"] = sorted(open_ids)
        workspace_info["open_question_count"] = len(open_ids)
        workspace_info["runs_aborted"] = _aborted_runs(proj) if proj.is_dir() else []

    decision = "allow" if not kit_problems else "deny"
    rule_id = "HAP-SESSION-OK" if not kit_problems else "HAP-KIT-CORRUPT"
    reason = (
        f"Canonical kit OK ({card_check.kit_hash(CANONICAL_KIT)[:12]}); "
        f"{len(available_tools)}/{len(tools) - len(manual_tools)} haparchida tools detected"
        + (f"; run by the user: {', '.join(manual_tools)}." if manual_tools else ".")
        if not kit_problems
        else "Canonical contract kit failed verification: " + "; ".join(kit_problems)
    )
    if workspace_info["open_questions"]:
        n = len(workspace_info["open_questions"])
        reason += f" {n} open question(s) wait for the user's decision (haparchida-aec-orchestrator questions)."
    if workspace_info.get("runs_aborted"):
        reason += (f" {len(workspace_info['runs_aborted'])} converter run(s) aborted because the server that "
                   "started them stopped; run them again.")
    return {
        "event": "session_start",
        "decision": decision,
        "rule_id": rule_id,
        "reason": reason,
        "kit_ok": not kit_problems,
        "kit_hash": card_check.kit_hash(CANONICAL_KIT),
        "available_tools": available_tools,
        "missing_tools": missing_tools,
        "manual_tools": manual_tools,
        "workspace": workspace_info,
        "binding_rules": BINDING_BRIEFING,
    }


def _self_test() -> int:
    res = evaluate_session_start(None)
    assert res["event"] == "session_start"
    assert res["decision"] == "allow", res
    assert res["kit_ok"] is True
    assert len(res["binding_rules"]) == 6
    print("OK session_briefing self-test passed (4 checks)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="haparchida neutral session_start briefing hook.")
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
    result = evaluate_session_start(proj)
    return emit_hook_result(result, as_json=not args.text)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
