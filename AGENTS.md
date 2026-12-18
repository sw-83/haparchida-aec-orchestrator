# AGENTS.md — haparchida-aec-orchestrator

Vendor-neutral operating guide for any AI coding or AEC assistant (Claude Code, Codex, Gemini/Antigravity, Cursor, Windsurf, LM Studio, or custom agent loops) working with `haparchida-aec-orchestrator` and the `haparchida-*` converter series.

## Purpose

`haparchida-aec-orchestrator` is the hub for the `haparchida-*` AEC converters:

| Tool | CLI | License | Scope | Card / MCP |
|---|---|---|---|---|
| `haparchida-cde-json` | `cde-json` | Apache-2.0 | CDE registers, ISO 19650 folders, BCF, openCDE, ICDD, MIDP 5C | Native `haparchida.card/1` + `--context`; read-only MCP |
| `haparchida-ifc-json` | `ifc-json` | Apache-2.0 | IFC4 / IFC2X3 / IFC4X3 models -> compact & ifcJSON, bSDD URIs, BOT graph, round-trip | Native `haparchida.card/1` + `--context`; CLI-first |
| `haparchida-vectorpdf-json` | `vectorpdf-json` | Apache-2.0 | Architectural vector PDF drawings (title blocks, legends, rooms, OCG) | Native `haparchida.card/1` + `--context`; read-only MCP |
| `haparchida-pdf-markdown` | `python3 -m pdf_markdown convert` | AGPL-3.0-only (optional external) | Prose/table/standard/specification PDFs -> Markdown + JSON/chunks | Hub adapter, optional MCP |
| `haparchida-outlook-markdown` | `python3 -m outlook_markdown`, run by the user, never by an agent (the archive holds private mail) | MIT (optional external) | Exported Outlook archive (`.pst`, `.ost`, `.olm`, `.eml`, `.mbox`) -> one Markdown note per e-mail, and `mail_context.jsonl`, the mail background that `questions` and `monitor` show | Hub adapter (notes read by `sync`), no MCP |
| `haparchida-dms_ecm-json` | — | — | Optional future external repository for DMS/ECM exports (excluded from this release) | — |
| `haparchida-aec-orchestrator` | `haparchida-aec-orchestrator` | Apache-2.0 | Canonical card contract (`haparchida.card/1`), registry reconciliation, IDS/LOIN/SHACL verification, ICDD/BOT export, `GLD01_EU` benchmark, opt-in loopback AI, neutral agent kit | Hub CLI, 3-layer inspector MCP server (`mcp --project <dir>`, 21 tools) |

## Binding Governance Rules (from `CARD_SPEC.md`)

1. **English default:** Normalized keys and enum values are English; original source text stays verbatim in `raw`.
2. **Provenance always:** Every claim records producer tool/version, source SHA-256, rule, and evidence pointer.
3. **Never overwrite observed values:** Resolved values live in a separate view; raw observations stay intact.
4. **Never auto-resolve conflicts:** When two confident sources disagree, record an open question for a human.
5. **Local AI is opt-in, loopback-only, proposals-only:** Only `127.0.0.1`, `::1`, or `localhost` endpoints are permitted. AI never resolves conflicts and never sends project data to cloud APIs unless the user explicitly runs an external tool.
6. **Privacy first:** Never write absolute user home paths, email addresses, or person names into cards, registries, or event logs.
7. **Never hand-edit generated files or converter kit copies:** Do not hand-edit `_orchestrator/registry.json`, `_orchestrator/_status.md`, `_orchestrator/events.jsonl`, or `<converter>/contract/`. Use the CLI (`contract export`, `validate`, `agent`).
8. **Respect license boundaries:** Never copy AGPL code from `haparchida-pdf-markdown` into Apache-2.0 repositories. Interact with it strictly as an external CLI or optional stdio MCP server.

## Neutral Agent Kit

The full LLM-neutral agent package ships inside `aec_orchestrator/agent_kit/`:
- `defaults/agent_settings.json` — default settings (`haparchida.agent_settings/1`) and JSON Schema
- `agents/` — 8 specialist subagent specifications (coordinator, 4 converter specialists, ISO 19650 Information Manager, Compliance & Permit Auditor, Handover/AIM/DBL Specialist)
- `skills/` — 7 Open Agent Skills (`<name>/SKILL.md`)
- `workflows/` — 6 step-by-step Markdown runbooks
- `hooks/` — 4 pure-stdlib lifecycle hooks (`hooks.json`, neutral CLI & JSON stdin/stdout protocol)
  - A runtime that sends the JSON payload on stdin writes it and closes stdin right away. Without CLI flags a hook waits `HAPARCHIDA_HOOK_STDIN_WAIT` seconds (default 0.5) and otherwise runs without the payload, so a runtime that cannot send it in time passes the context as CLI flags.
- `mcp/` — standard stdio `mcpServers` bundle and client-neutral guide
- `defaults/converter_runs.json` — the fixed argument recipes the inspector may use to run a converter after the user confirms

## Sync and the registry

`haparchida-aec-orchestrator sync <project>` reconciles native converter cards (`cde-json`, `ifc-json`, `vectorpdf-json`) plus hub adapters (`pdf-markdown`, `outlook-markdown`, IDS/LOIN/SHACL validation reports) into `_orchestrator/registry.json`, `decision_graph.json`, `events.jsonl` and `_status.md`. A second `sync` on unchanged inputs changes nothing. Conflicts between sources, ambiguous links, changed file content, georeferencing mismatches, validation failures and storey levels become open questions; `sync` applies the user's decisions. The MCP tools `get_entity`, `find_entities`, `trace_artifact`, `get_claims`, `query_issues`, `query_validations`, `get_decision_graph` and `search_claims` read the registry.

## Open questions and the user's decisions

Open questions are the user's to decide. Show them with their values and sources (`questions`, or the MCP tool `list_open_questions`) and record only the user's own answer (`decide`, or `record_decision`, which asks the user to confirm). Never answer a question yourself, never edit `_orchestrator/decisions.jsonl` by hand, and start a converter run (`run_converter`) only when the user asks. See `skills/orchestrator-monitor/SKILL.md` and `workflows/06-monitor-and-decide.md`.

## Quick CLI Commands

```bash
haparchida-aec-orchestrator agent status
haparchida-aec-orchestrator agent validate
haparchida-aec-orchestrator agent init --to /path/to/project
haparchida-aec-orchestrator agent mcp-config --project /path/to/project
haparchida-aec-orchestrator sync /path/to/project --llm off
haparchida-aec-orchestrator export /path/to/project --format icdd --out /path/to/handover.icdd
haparchida-aec-orchestrator bench --llm off --json
haparchida-aec-orchestrator monitor --project /path/to/project
haparchida-aec-orchestrator questions --project /path/to/project
haparchida-aec-orchestrator decide --project /path/to/project Q-1a2b3c4d --value B
haparchida-aec-orchestrator contract verify
haparchida-aec-orchestrator validate /path/to/cards/
python3 -m unittest discover -s tests -v
```
