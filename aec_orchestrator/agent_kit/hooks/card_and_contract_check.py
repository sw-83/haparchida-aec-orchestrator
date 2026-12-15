# SPDX-License-Identifier: Apache-2.0
"""Neutral post_action hook: validates *.card.json outputs and contract kit integrity."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from ...contract import card_check
from ...kit_tools import CANONICAL_KIT
from ._common import cli_context_given, emit_hook_result, read_stdin_payload


def evaluate_post_action(target: Path | None = None) -> dict[str, Any]:
    """Validate cards and/or contract kits found at `target`."""
    problems: list[str] = []
    cards_checked = 0
    kits_checked = 0

    if target is None:
        kit_issues = card_check.verify_kit(CANONICAL_KIT)
        kits_checked = 1
        problems.extend(f"canonical_kit: {p}" for p in kit_issues)
    else:
        t = Path(target)
        if not t.exists():
            problems.append(f"target does not exist: {t}")
        elif t.is_file():
            if t.name.endswith(".card.json"):
                cards_checked += 1
                try:
                    data = json.loads(t.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    problems.append(f"{t.name}: {exc}")
                else:
                    for issue in card_check.validate_card(data):
                        problems.append(f"{t.name}: {issue}")
            elif t.name == card_check.KIT_MANIFEST:
                kits_checked += 1
                for issue in card_check.verify_kit(t.parent):
                    problems.append(f"{t.parent.name}: {issue}")
        else:
            for card_path in sorted(t.rglob("*.card.json")):
                cards_checked += 1
                try:
                    data = json.loads(card_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    problems.append(f"{card_path.name}: {exc}")
                    continue
                for issue in card_check.validate_card(data):
                    problems.append(f"{card_path.name}: {issue}")
            for kit_manifest in sorted(t.rglob(card_check.KIT_MANIFEST)):
                kits_checked += 1
                for issue in card_check.verify_kit(kit_manifest.parent):
                    problems.append(f"{kit_manifest.parent.name}: {issue}")

    if problems:
        return {
            "event": "post_action",
            "decision": "deny",
            "rule_id": "HAP-POST-INVALID",
            "reason": f"{len(problems)} validation issue(s) across {cards_checked} card(s) and {kits_checked} kit(s)",
            "cards_checked": cards_checked,
            "kits_checked": kits_checked,
            "problems": problems,
        }

    return {
        "event": "post_action",
        "decision": "allow",
        "rule_id": "HAP-POST-OK",
        "reason": f"validated {cards_checked} card(s) and {kits_checked} contract kit(s) with 0 issues",
        "cards_checked": cards_checked,
        "kits_checked": kits_checked,
        "problems": [],
    }


def _self_test() -> int:
    # 1. Default canonical kit check passes
    r1 = evaluate_post_action(None)
    assert r1["decision"] == "allow" and r1["kits_checked"] == 1, r1

    # 2. Broken card fails deterministically
    with tempfile.TemporaryDirectory() as tmp:
        bad = Path(tmp) / "broken.card.json"
        bad.write_text('{"schema": "haparchida.card/1"}', encoding="utf-8")
        r2 = evaluate_post_action(Path(tmp))
        assert r2["decision"] == "deny" and r2["cards_checked"] == 1 and r2["problems"], r2

    print("OK card_and_contract_check self-test passed (2 checks)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="haparchida neutral post_action card & contract validator.")
    parser.add_argument("--path", type=Path, default=None, help="File or directory to validate.")
    parser.add_argument("--project", type=Path, default=None, help="Alias for --path pointing at a project folder.")
    parser.add_argument("--text", action="store_true", help="Print human-readable single-line summary.")
    parser.add_argument("--self-test", action="store_true", help="Run built-in self-test.")
    args = parser.parse_args(argv)

    if args.self_test:
        return _self_test()

    payload = read_stdin_payload(cli_mode=cli_context_given(args))
    target = args.path or args.project
    if target is None:
        raw = payload.get("path") or payload.get("project")
        if raw:
            target = Path(str(raw))
    result = evaluate_post_action(target)
    return emit_hook_result(result, as_json=not args.text)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
