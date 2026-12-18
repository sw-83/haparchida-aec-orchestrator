# SPDX-License-Identifier: Apache-2.0
"""Command line interface: `haparchida-aec-orchestrator <command>`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .agent_kit.hooks import (
    card_and_contract_check,
    safety_and_privacy_guard,
    session_briefing,
    workspace_consistency_check,
)
from .agent_tools import (
    collect_agent_status,
    init_project_agent_workspace,
    render_mcp_config,
    validate_agent_kit,
    validate_settings_file,
)
from .contract import card_check
from .kit_tools import CANONICAL_KIT, check_kit_copy, export_kit, find_repo_kits, write_manifest


def _cmd_contract(args: argparse.Namespace) -> int:
    if args.contract_cmd == "hash":
        print(card_check.kit_hash(CANONICAL_KIT))
        return 0
    if args.contract_cmd == "verify":
        problems = card_check.verify_kit(CANONICAL_KIT)
        for p in problems:
            print(f"FAIL {p}")
        if not problems:
            print(f"OK canonical kit {card_check.kit_hash(CANONICAL_KIT)}")
        return 1 if problems else 0
    if args.contract_cmd == "manifest":
        new_hash = write_manifest(CANONICAL_KIT)
        print(f"KIT.sha256 rewritten; kit hash {new_hash}")
        print(f'Update every contract_pin.py to: EXPECTED_KIT_SHA256 = "{new_hash}"')
        return 0
    if args.contract_cmd == "export":
        copied = export_kit(Path(args.to))
        for rel in copied:
            print(f"copied {rel}")
        print(f'Pin in <package>/contract_pin.py: EXPECTED_KIT_SHA256 = "{card_check.kit_hash(CANONICAL_KIT)}"')
        return 0
    if args.contract_cmd == "check":
        failed = False
        for repo in args.repo:
            kits = find_repo_kits(Path(repo))
            if not kits:
                print(f"FAIL {repo}: no <package>/contract/KIT.sha256 found")
                failed = True
                continue
            for kit_dir in kits:
                report = check_kit_copy(kit_dir)
                label = kit_dir.relative_to(Path(repo)).as_posix() if kit_dir.is_relative_to(Path(repo)) else str(kit_dir)
                if report.ok:
                    print(f"OK   {Path(repo).name}/{label} matches the canonical kit {card_check.kit_hash(CANONICAL_KIT)[:12]}")
                else:
                    failed = True
                    for p in report.problems:
                        print(f"FAIL {Path(repo).name}/{label}: {p}")
        return 1 if failed else 0
    raise AssertionError(args.contract_cmd)


def _iter_card_files(paths: list[str]):
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            yield from sorted(p.rglob("*.card.json"))
        else:
            yield p


def _cmd_validate(args: argparse.Namespace) -> int:
    failed = 0
    count = 0
    for path in _iter_card_files(args.paths):
        count += 1
        try:
            card = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"FAIL {path}: {exc}")
            failed += 1
            continue
        problems = card_check.validate_card(card)
        if problems:
            failed += 1
            for p in problems:
                print(f"FAIL {path}: {p}")
        else:
            print(f"OK   {path}")
    if count == 0:
        print("no card files found")
        return 1
    return 1 if failed else 0


def _cmd_agent(args: argparse.Namespace) -> int:
    if args.agent_cmd == "status":
        status = collect_agent_status(args.project)
        if args.json:
            print(json.dumps(status, indent=2, sort_keys=True, ensure_ascii=False))
        else:
            print(f"Agent kit: {'OK' if status['agent_kit_ok'] else 'FAIL'} (v{status['kit_version']})")
            print(
                f"  Components: {status['counts']['agents']} agents, {status['counts']['skills']} skills, "
                f"{status['counts']['workflows']} workflows, {status['counts']['hooks']} hooks, "
                f"{status['counts']['mcp_servers']} MCP templates"
            )
            print(f"  Canonical card kit: {'OK' if status['canonical_kit_ok'] else 'FAIL'} ({status['canonical_kit_hash'][:12]})")
            for name, info in status["series"].items():
                marker = "USER" if info.get("manual") else ("OK  " if info["available"] else "MISS")
                opt = " (optional external)" if info["optional_external"] else ""
                print(f"  [{marker}] {name:16s} | {info['license']:13s} | {info['cli']}{opt}")
            if status["project"] is not None:
                ps = status["project"]
                print(
                    f"  Project: initialized={ps['initialized']} agents_md={ps['has_agents_md']} "
                    f"mcp_json={ps['has_mcp_json']} cards={ps['card_count']}"
                )
        return 0 if (status["agent_kit_ok"] and status["canonical_kit_ok"]) else 1

    if args.agent_cmd == "validate":
        if args.settings is not None:
            problems = validate_settings_file(args.settings)
            label = str(args.settings)
        else:
            problems = validate_agent_kit()
            label = "bundled agent_kit"
        for p in problems:
            print(f"FAIL {label}: {p}")
        if not problems:
            print(f"OK   {label}")
        return 1 if problems else 0

    if args.agent_cmd == "init":
        written = init_project_agent_workspace(
            args.to,
            include_pdf_markdown=args.include_pdf_markdown,
            force=args.force,
        )
        for rel in written:
            print(f"created {rel}")
        return 0

    if args.agent_cmd == "mcp-config":
        cfg = render_mcp_config(
            args.project,
            include_pdf_markdown=args.include_pdf_markdown,
            include_planned=args.include_planned,
            python_executable=args.python_cmd,
        )
        print(json.dumps(cfg, indent=2, ensure_ascii=False))
        return 0

    if args.agent_cmd == "hook":
        hook_argv: list[str] = []
        if args.self_test:
            hook_argv.append("--self-test")
        else:
            if args.text:
                hook_argv.append("--text")
            if args.event in {"session-start", "session-stop"}:
                if args.project is not None:
                    hook_argv += ["--project", str(args.project)]
            elif args.event == "post-action":
                if args.path is not None:
                    hook_argv += ["--path", str(args.path)]
                elif args.project is not None:
                    hook_argv += ["--project", str(args.project)]
            elif args.event == "pre-action":
                if args.action:
                    hook_argv += ["--action", args.action]
                if args.path is not None:
                    hook_argv += ["--path", str(args.path)]
                if args.command_str:
                    hook_argv += ["--command", args.command_str]
                if args.url:
                    hook_argv += ["--url", args.url]
                if args.content:
                    hook_argv += ["--content", args.content]

        dispatch = {
            "session-start": session_briefing.main,
            "pre-action": safety_and_privacy_guard.main,
            "post-action": card_and_contract_check.main,
            "session-stop": workspace_consistency_check.main,
        }
        return int(dispatch[args.event](hook_argv))

    raise AssertionError(args.agent_cmd)


def _cmd_monitor(args: argparse.Namespace) -> int:
    from .monitor import Workspace, build_snapshot, record_history
    from .monitor.dashboard import render_file
    from .monitor.runs import mark_aborted_runs

    ws = Workspace.open(args.project)
    if not args.no_record:
        mark_aborted_runs(ws)
    snap = build_snapshot(ws)
    if not args.no_record:
        record_history(ws, snap)
    if args.html is not None:
        out = Path(args.html)
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(render_file(snap), encoding="utf-8")
        except OSError as exc:
            raise ValueError(f"cannot write {out}: {exc.strerror or exc}") from None
        print(f"wrote {out} (open it in a browser; it loads nothing from the network)")
    if args.json:
        print(json.dumps(snap, indent=2, ensure_ascii=False, sort_keys=True))
        return 0
    if args.html is not None:
        return 0
    qc = snap["question_counts"]
    print(f"Project {snap['workspace']}: {qc['open']} open question(s), {qc['decided']} decided, {qc['dismissed']} dismissed")
    for tile in snap["series"]:
        counts = ", ".join(f"{k} {v}" for k, v in tile["counts"].items())
        last = tile["last_run"] or "-"
        print(f"  {tile['tool']:17s} {tile['state']:15s} last run {last:22s} {counts}")
    hub = snap["hub"]
    print(f"  {'aec-orchestrator':17s} kit {hub['kit_hash'][:12]} {'OK' if hub['kit_ok'] else 'FAIL'}, settings {hub['settings']}")
    if hub.get("runs_aborted"):
        print(f"{hub['runs_aborted']} converter run(s) aborted (the server that started them stopped); run them again.")
    mail = snap["mail_context"]
    if mail["present"]:
        print(f"Mail background: {mail['statements']} statement(s), mails up to {mail['last_mail'][:10] or 'unknown date'}"
              + (f", {mail['skipped']} line(s) skipped" if mail["skipped"] else "") + (f"; {mail['problem']}" if mail["problem"] else ""))
        if mail["decisions_with_newer_mail"]:
            print(f"Decisions with newer mails: {mail['decisions_with_newer_mail']} (run 'questions' to see them)")
    if qc["open"]:
        print("Run 'haparchida-aec-orchestrator questions --project <folder>' to see what waits for you.")
    return 0


def _cmd_questions(args: argparse.Namespace) -> int:
    from .monitor import Workspace, build_snapshot
    from .monitor.mail_context import statement_text

    snap = build_snapshot(Workspace.open(args.project))
    qs = [q for q in snap["questions"] if args.all or q["state"] == "open"]
    if args.json:
        print(json.dumps(qs, indent=2, ensure_ascii=False, sort_keys=True))
        return 0
    if not qs:
        print("Nothing is waiting for you." if not args.all else "No questions.")
    for q in qs:
        print(f"{q['id']}  [{q['state']}] {q['tool']} · {q['title']}")
        print(f"    {q['text']}")
        for v in q["values"]:
            print(f"    - {v['label']}: {v['value']}  ({v['source']})")
        answers = [o["value"] for o in q["options"] if o["kind"] in {"value", "option"}]
        if answers:
            print(f"    answers: {', '.join(answers)}  (or your own value, or --dismiss)")
        _print_mails(q)
        print(f"    waiting since {q['waiting_since'] or '-'}; {q['decide_command']}")
    newer = [q for q in snap["questions"] if q.get("newer_mail")]
    if newer:
        print(f"\nDecisions with newer mails: {len(newer)} (your answers stay valid until you change them)")
    for q in newer:
        hint = q["newer_mail"]
        late = {"imported_later": "  (imported after your decision)", "applies_now": "  (in force since then)"}.get(hint["reason"], "")
        print(f"{q['id']}  {q['subject'] or q['source']} · {q['key']} = {q['decision']['value']}, decided {str(q['decision']['at'])[:10]}")
        print(f"    {statement_text(hint['statement'])}{late}")
        print(f"    to keep your answer: {hint['command']}")
    return 0


def _print_mails(question: dict) -> None:
    from .monitor.mail_context import statement_text

    background = question.get("mail_background")
    if background:
        print("    mail background:")
        for row in background["statements"]:
            print(f"      {statement_text(row)}")
        if background["more"]:
            print(f"      and {background['more']} earlier")


def _cmd_decide(args: argparse.Namespace) -> int:
    from .monitor import Workspace, build_snapshot, record_decision, record_history
    from .monitor.questions import find_question

    ws = Workspace.open(args.project)
    snap = build_snapshot(ws)
    question = find_question(snap["questions"], args.question_id)
    if question is None:
        print(f"error: no current question {args.question_id} (run 'questions --all' to list them)", file=sys.stderr)
        return 2
    entry, appended = record_decision(
        ws,
        question,
        value=args.value,
        dismiss=args.dismiss,
        note=args.note or "",
        via="cli",
        actor_role=args.actor_role,
        rationale_code=args.rationale_code,
        evidence_refs=args.evidence_ref,
    )
    record_history(ws, build_snapshot(ws))
    what = "dismissed" if entry["dismissed"] else f"answered {entry['value']!r}"
    print(f"{'recorded' if appended else 'already recorded'} {entry['decision_id']}: {question['id']} {what}")
    if question.get("tool") == "aec-orchestrator":
        print("run 'sync' to apply it to the registry")
    return 0


def _cmd_sync(args: argparse.Namespace) -> int:
    from .monitor import Workspace, build_snapshot, record_history
    from .monitor.runs import mark_aborted_runs
    from .sync import run_sync

    ws = Workspace.open(args.project)
    mark_aborted_runs(ws)
    try:
        result = run_sync(ws, generated_at=args.generated_at, llm=args.llm)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    record_history(ws, build_snapshot(ws))
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True))
    else:
        stats = result["stats"]
        print(f"registry: {result['registry']} ({'written' if result['registry_written'] else 'unchanged'}); "
              f"events appended: {result['events_appended']}")
        print("cards: " + ", ".join(f"{k} {v}" for k, v in stats["cards"].items())
              + " | entities: " + ", ".join(f"{k} {v}" for k, v in stats["entities"].items())
              + " | links: " + (", ".join(f"{k} {v}" for k, v in stats["links"].items()) or "none"))
        n = len(result["open_questions"])
        print(f"{n} open question(s) from sync" + (": see _orchestrator/_status.md or 'questions'" if n else ""))
    if args.fail_on_conflicts and result["open_questions"]:
        return 3
    return 0


def _cmd_mcp(args: argparse.Namespace) -> int:
    try:
        from .mcp_server import run_stdio
    except ImportError as exc:
        print(
            "error: the MCP server needs the optional extra: run pip install -e '.[mcp]' in the repository folder "
            f"({exc})",
            file=sys.stderr,
        )
        return 2
    run_stdio(args.project)
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    from .export import export_project

    res = export_project(args.project, fmt=args.format, out_path=args.out)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False, sort_keys=True))
    else:
        print(f"exported {res['format']} -> {res['out']}")
    return 0


def _cmd_bench(args: argparse.Namespace) -> int:
    from .bench import run_benchmark

    res = run_benchmark(out_dir=args.out, llm=args.llm)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False, sort_keys=True))
    else:
        m = res["metrics"]
        print(
            f"Benchmark {res['benchmark_id']} ({res['llm']}): {'PASS' if res['passed'] else 'FAIL'} | "
            f"links P={m['link_precision']:.2f} R={m['link_recall']:.2f} | "
            f"errors {m['detected_errors']}/{m['total_injected_errors']} ({m['conflict_recall']:.2f}) | "
            f"wrong_fills={m['wrong_fills']} | deterministic={m['deterministic']}"
        )
    return 0 if res["passed"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="haparchida-aec-orchestrator",
        description="Reconcile haparchida converter cards (CDE, IFC, vector PDF) and provide an LLM-neutral agent kit.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_contract = sub.add_parser("contract", help="maintain the shared card contract kit")
    csub = p_contract.add_subparsers(dest="contract_cmd", required=True)
    csub.add_parser("hash", help="print the canonical kit hash")
    csub.add_parser("verify", help="check the canonical kit against its KIT.sha256")
    csub.add_parser("manifest", help="rewrite KIT.sha256 after a deliberate kit change")
    p_export = csub.add_parser("export", help="copy the kit into a converter repository")
    p_export.add_argument("--to", required=True, help="target folder <repo>/<package>/contract")
    p_check = csub.add_parser("check", help="check kit copies and pins in converter repositories")
    p_check.add_argument("--repo", nargs="+", required=True, help="repository root folder(s)")
    p_contract.set_defaults(func=_cmd_contract)

    p_validate = sub.add_parser("validate", help="validate card files (*.card.json) or folders of cards")
    p_validate.add_argument("paths", nargs="+")
    p_validate.set_defaults(func=_cmd_validate)

    p_agent = sub.add_parser("agent", help="operate the LLM-neutral agent kit (defaults, hooks, MCP, skills, workflows)")
    asub = p_agent.add_subparsers(dest="agent_cmd", required=True)

    p_astatus = asub.add_parser("status", help="check agent kit integrity and probe installed haparchida CLIs")
    p_astatus.add_argument("--project", type=Path, default=None, help="optional project workspace folder")
    p_astatus.add_argument("--json", action="store_true", help="emit machine-readable JSON")

    p_aval = asub.add_parser("validate", help="validate the bundled agent kit or a project agent_settings.json file")
    p_aval.add_argument("settings", type=Path, nargs="?", default=None, help="optional path to agent_settings.json")

    p_ainit = asub.add_parser("init", help="scaffold neutral _orchestrator/agent_settings.json, mcp.json, and AGENTS.md")
    p_ainit.add_argument("--to", type=Path, required=True, help="target project workspace folder")
    p_ainit.add_argument(
        "--include-pdf-markdown",
        action="store_true",
        help="opt in to external AGPL-3.0-only haparchida-pdf-markdown in mcp.json",
    )
    p_ainit.add_argument("--force", action="store_true", help="overwrite existing scaffolded files")

    p_amcp = asub.add_parser("mcp-config", help="render standard vendor-neutral mcpServers JSON for a project")
    p_amcp.add_argument("--project", type=Path, default=Path("."), help="project workspace folder (default: .)")
    p_amcp.add_argument("--include-pdf-markdown", action="store_true", help="include optional external haparchida-pdf-markdown")
    p_amcp.add_argument("--include-planned", action="store_true", help="include server templates marked planned (none at present; kept for older scripts)")
    p_amcp.add_argument("--python-cmd", default="python3", help="Python interpreter command for module MCP servers")

    p_ahook = asub.add_parser("hook", help="run one of the vendor-neutral lifecycle hooks")
    p_ahook.add_argument(
        "event",
        choices=("session-start", "pre-action", "post-action", "session-stop"),
        help="neutral lifecycle hook event",
    )
    p_ahook.add_argument("--project", type=Path, default=None, help="optional project directory")
    p_ahook.add_argument("--path", type=Path, default=None, help="target file or directory for pre/post hooks")
    p_ahook.add_argument("--action", default="", help="action kind for pre-action hook")
    p_ahook.add_argument("--command", dest="command_str", default="", help="shell command for pre-action hook")
    p_ahook.add_argument("--url", default="", help="LLM URL for pre-action loopback guard")
    p_ahook.add_argument("--content", default="", help="serialized content for pre-action privacy check")
    p_ahook.add_argument("--text", action="store_true", help="print compact human-readable line instead of JSON")
    p_ahook.add_argument("--self-test", action="store_true", help="run the hook's built-in self-test")

    p_agent.set_defaults(func=_cmd_agent)

    p_mon = sub.add_parser("monitor", help="show the status of every converter, the hub and the open questions")
    p_mon.add_argument("--project", type=Path, default=Path("."), help="project workspace folder (default: .)")
    p_mon.add_argument("--json", action="store_true", help="print the haparchida.monitor/1 snapshot")
    p_mon.add_argument("--html", type=Path, default=None, help="write the dashboard as one offline HTML file")
    p_mon.add_argument(
        "--no-record", action="store_true", help="do not add a point to _orchestrator/monitor_history.jsonl"
    )
    p_mon.set_defaults(func=_cmd_monitor)

    p_q = sub.add_parser("questions", help="list the open questions that wait for your answer")
    p_q.add_argument("--project", type=Path, default=Path("."), help="project workspace folder (default: .)")
    p_q.add_argument("--all", action="store_true", help="include answered and dismissed questions")
    p_q.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    p_q.set_defaults(func=_cmd_questions)

    p_d = sub.add_parser("decide", help="answer an open question; appended to _orchestrator/decisions.jsonl")
    p_d.add_argument("question_id", help="question ID, e.g. Q-1a2b3c4d")
    p_d.add_argument("--project", type=Path, default=Path("."), help="project workspace folder (default: .)")
    dgroup = p_d.add_mutually_exclusive_group(required=True)
    dgroup.add_argument("--value", help="your answer (one of the listed answers or your own value)")
    dgroup.add_argument("--dismiss", action="store_true", help="mark the question as not relevant")
    p_d.add_argument("--note", default="", help="optional note (no e-mail addresses or home paths)")
    p_d.add_argument("--actor-role", default=None, help="optional contractual role (e.g. appointing_party, lead_appointed_party, task_team)")
    p_d.add_argument("--rationale-code", default=None, help="optional structured rationale code (e.g. cde_register_authoritative, model_verified)")
    p_d.add_argument("--evidence-ref", action="append", default=[], help="optional evidence reference ID/pointer (repeatable)")
    p_d.set_defaults(func=_cmd_decide)

    p_s = sub.add_parser("sync", help="reconcile the project's cards into _orchestrator/registry.json, events.jsonl and _status.md")
    p_s.add_argument("project", help="project folder")
    p_s.add_argument("--llm", choices=["off", "lmstudio", "ollama", "openai"], default="off",
                     help="opt-in loopback-only local AI adjudication (default: off)")
    p_s.add_argument("--generated-at", help="fixed RFC 3339 time for the registry (default: from the cards)")
    p_s.add_argument("--fail-on-conflicts", action="store_true", help="exit 3 when sync leaves open questions")
    p_s.add_argument("--json", action="store_true", help="print the result as JSON")
    p_s.set_defaults(func=_cmd_sync)

    p_m = sub.add_parser("mcp", help="run the inspector MCP server over stdio (needs the 'mcp' extra)")
    p_m.add_argument("--project", type=Path, default=Path("."), help="project workspace folder (default: .)")
    p_m.set_defaults(func=_cmd_mcp)

    p_exp = sub.add_parser("export", help="export _orchestrator/registry.json to ISO 21597 .icdd or BOT/ICDD JSON-LD")
    p_exp.add_argument("project", help="project workspace folder")
    p_exp.add_argument("--format", choices=["icdd", "jsonld"], required=True, help="export format")
    p_exp.add_argument("--out", type=Path, required=True, help="destination file path (.icdd or .jsonld)")
    p_exp.add_argument("--json", action="store_true", help="print result summary as JSON")
    p_exp.set_defaults(func=_cmd_export)

    p_bench = sub.add_parser("bench", help="run the European Golden Benchmark (GLD01_EU) and score accuracy & determinism")
    p_bench.add_argument("--out", type=Path, default=None, help="optional directory to write workspace, benchmark_results.json, and BENCHMARK_REPORT.md")
    p_bench.add_argument("--llm", choices=["off", "lmstudio", "ollama", "openai"], default="off", help="LLM mode for benchmark")
    p_bench.add_argument("--json", action="store_true", help="print full benchmark result as JSON")
    p_bench.set_defaults(func=_cmd_bench)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
