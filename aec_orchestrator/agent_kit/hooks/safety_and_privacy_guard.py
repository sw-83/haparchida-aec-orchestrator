# SPDX-License-Identifier: Apache-2.0
"""Neutral pre_action guard: loopback-only LLM, card privacy, generated files, and destructive commands."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

from ._common import (
    cli_context_given,
    detect_privacy_leaks,
    emit_hook_result,
    is_loopback_url,
    normalize_path_str,
    read_stdin_payload,
)

MUTATING_ACTIONS = frozenset({"write_file", "edit_file", "delete_file", "write", "edit", "delete"})

GENERATED_ORCHESTRATOR_FILES = frozenset(
    {
        "_orchestrator/registry.json",
        "_orchestrator/_status.md",
        "_orchestrator/events.jsonl",
        "_orchestrator/decisions.jsonl",
        "_orchestrator/proposals.jsonl",
    }
)

CONVERTER_KIT_RE = re.compile(r"(?:^|/)(?:cde_json|ifc_json|vectorpdf_json)/contract(?:/|$)")
LLM_URL_IN_CMD_RE = re.compile(
    r"(?:--llm-url(?:=|\s+)|HAPARCHIDA_AEC_ORCHESTRATOR_LLM_URL=)(['\"]?)(\S+)\1"
)
DESTRUCTIVE_PATTERNS = [
    (re.compile(r"\brm\b(?=[^\n;|&]*\s(?:-[a-zA-Z]*[rR]|--recursive\b))(?=[^\n;|&]*\s(?:-[a-zA-Z]*f|--force\b))"),
     "recursive forced deletion (`rm -rf`)"),
    (re.compile(r"\brm\b[^\n]*(?:_history|_orchestrator|raw/)"), "deletion targeting _history, _orchestrator, or raw/"),
    (re.compile(r"\bgit\s+reset\s+--hard\b"), "destructive git reset --hard"),
    (re.compile(r"\bgit\b[^\n;|&]*\spush\b[^\n;|&]*\s(?:--force|-[a-zA-Z]*f|\+\S)"), "force push"),
    (re.compile(r"\bDROP\s+TABLE\b", re.IGNORECASE), "SQL DROP TABLE"),
]


def _matches_generated_orchestrator(path_norm: str) -> bool:
    for suffix in GENERATED_ORCHESTRATOR_FILES:
        if path_norm == suffix or path_norm.endswith("/" + suffix):
            return True
    return False


def _is_privacy_sensitive_artifact(path_norm: str) -> bool:
    return (
        path_norm.endswith(".card.json")
        or "/_orchestrator/" in f"/{path_norm}"
        and path_norm.endswith((".json", ".jsonl"))
    )


def evaluate_pre_action(payload: dict[str, Any]) -> dict[str, Any]:
    """Evaluate a neutral pre_action payload and return allow, deny, or ask."""
    action = str(payload.get("action") or "").strip().lower()
    path_norm = normalize_path_str(payload.get("path"))
    command = str(payload.get("command") or "")
    url = str(payload.get("url") or "").strip()
    content = str(payload.get("content") or "")

    # 1. Loopback-only LLM guard (explicit URL or URL embedded in CLI command)
    candidate_urls: list[str] = []
    if url:
        candidate_urls.append(url)
    for match in LLM_URL_IN_CMD_RE.finditer(command):
        candidate_urls.append(match.group(2))
    for candidate in candidate_urls:
        ok, reason = is_loopback_url(candidate)
        if not ok:
            return {
                "event": "pre_action",
                "decision": "deny",
                "rule_id": "HAP-LLM-LOOPBACK",
                "reason": reason,
            }

    # 2. Never hand-edit generated orchestrator outputs
    if path_norm and (action in MUTATING_ACTIONS or not action):
        if _matches_generated_orchestrator(path_norm):
            return {
                "event": "pre_action",
                "decision": "deny",
                "rule_id": "HAP-GENERATED-FILE",
                "reason": f"refusing direct mutation of generated orchestrator file: {path_norm}",
            }

        # 3. Never edit converter contract kit copies directly
        if CONVERTER_KIT_RE.search(path_norm):
            return {
                "event": "pre_action",
                "decision": "deny",
                "rule_id": "HAP-CONVERTER-KIT",
                "reason": (
                    f"refusing direct edit to converter contract kit copy ({path_norm}); "
                    "edit canonical contract/ and run `haparchida-aec-orchestrator contract export`"
                ),
            }

    # 4. Privacy / PII check on card and orchestrator JSON payloads
    if path_norm and content and _is_privacy_sensitive_artifact(path_norm):
        leaks = detect_privacy_leaks(content)
        if leaks:
            return {
                "event": "pre_action",
                "decision": "deny",
                "rule_id": "HAP-PRIVACY-CARD",
                "reason": f"privacy violation in {path_norm}: " + "; ".join(leaks),
            }

    # 5. Flag destructive shell commands for human confirmation
    if command:
        for pattern, label in DESTRUCTIVE_PATTERNS:
            if pattern.search(command):
                return {
                    "event": "pre_action",
                    "decision": "ask",
                    "rule_id": "HAP-DESTRUCTIVE-CMD",
                    "reason": f"destructive command requires explicit human confirmation: {label}",
                }

    return {
        "event": "pre_action",
        "decision": "allow",
        "rule_id": "HAP-OK",
        "reason": "action satisfies loopback, privacy, provenance, and safety rules",
    }


def _self_test() -> int:
    # 1. Loopback allowed
    r1 = evaluate_pre_action({"action": "http_request", "url": "http://127.0.0.1:1234/v1"})
    assert r1["decision"] == "allow", r1

    # 2. Remote LLM URL denied
    r2 = evaluate_pre_action({"action": "http_request", "url": "https://api.example.invalid/v1"})
    assert r2["decision"] == "deny" and r2["rule_id"] == "HAP-LLM-LOOPBACK", r2

    # 3. Remote LLM URL inside CLI command denied
    r3 = evaluate_pre_action({"action": "run_command", "command": "vectorpdf-json convert a.pdf --llm-url https://remote.invalid/v1"})
    assert r3["decision"] == "deny" and r3["rule_id"] == "HAP-LLM-LOOPBACK", r3

    # 4. Hand-edit of generated _orchestrator/registry.json denied
    r4 = evaluate_pre_action({"action": "write_file", "path": "project/_orchestrator/registry.json"})
    assert r4["decision"] == "deny" and r4["rule_id"] == "HAP-GENERATED-FILE", r4

    # 5. Direct edit of converter kit copy denied
    r5 = evaluate_pre_action({"action": "edit_file", "path": "haparchida-ifc-json/ifc_json/contract/vocab_v1.json"})
    assert r5["decision"] == "deny" and r5["rule_id"] == "HAP-CONVERTER-KIT", r5

    # 6. Privacy leak in card payload denied (using allowed synthetic placeholder path)
    r6 = evaluate_pre_action(
        {
            "action": "write_file",
            "path": "ifc_out/model.card.json",
            "content": '{"note": "/Users/username/project/model.ifc"}',
        }
    )
    assert r6["decision"] == "deny" and r6["rule_id"] == "HAP-PRIVACY-CARD", r6

    # 7. Destructive command requires human confirmation
    r7 = evaluate_pre_action({"action": "run_command", "command": "rm -rf _orchestrator/"})
    assert r7["decision"] == "ask" and r7["rule_id"] == "HAP-DESTRUCTIVE-CMD", r7

    # 8. Safe converter command allowed
    r8 = evaluate_pre_action({"action": "run_command", "command": "ifc-json raw/model.ifc -o ifc_out --json"})
    assert r8["decision"] == "allow", r8

    print("OK safety_and_privacy_guard self-test passed (8 checks)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="haparchida neutral pre_action safety & privacy guard.")
    parser.add_argument("--action", default="", help="Action type (write_file, edit_file, run_command, http_request).")
    parser.add_argument("--path", default="", help="Target file or folder path.")
    parser.add_argument("--command", default="", help="Shell command string.")
    parser.add_argument("--url", default="", help="LLM or API URL to verify.")
    parser.add_argument("--content", default="", help="Serialized content to screen for privacy leaks.")
    parser.add_argument("--content-file", type=Path, default=None, help="File whose text should be screened.")
    parser.add_argument("--text", action="store_true", help="Print human-readable single-line summary.")
    parser.add_argument("--self-test", action="store_true", help="Run built-in self-test.")
    args = parser.parse_args(argv)

    if args.self_test:
        return _self_test()

    payload = read_stdin_payload(cli_mode=cli_context_given(args))
    if args.action:
        payload["action"] = args.action
    if args.path:
        payload["path"] = args.path
    if args.command:
        payload["command"] = args.command
    if args.url:
        payload["url"] = args.url
    if args.content:
        payload["content"] = args.content
    elif args.content_file is not None and args.content_file.is_file():
        payload["content"] = args.content_file.read_text(encoding="utf-8", errors="replace")

    result = evaluate_pre_action(payload)
    return emit_hook_result(result, as_json=not args.text)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
