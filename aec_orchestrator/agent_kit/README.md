# haparchida LLM-Neutral Agent Kit (`haparchida.agent_kit/1`)

A public, vendor-neutral agent configuration bundle for controlling the `haparchida-*` AEC converter series from any AI assistant or agent runtime.

- **License:** Apache-2.0 (`haparchida-pdf-markdown` is referenced strictly as an optional external `AGPL-3.0-only` CLI/MCP server; no code is copied).
- **Runtime dependencies:** Python ≥ 3.10 standard library only (the hub inspector MCP server needs the optional `mcp` extra).
- **No personal or vendor lock-in:** No hardcoded user directories, no private IDE paths, and no proprietary tool schemas.

## Contents

| Folder | Schema / Format | Purpose |
|---|---|---|
| `defaults/` | `haparchida.agent_settings/1` + JSON Schema 2020-12 | Canonical default settings (`agent_settings.json`), schema, and project `AGENTS.project.md` template |
| `agents/` | Portable Markdown + YAML frontmatter | 8 agents: 1 coordinator, 4 converter specialists (`cde`, `ifc`, `vectorpdf`, `pdf-markdown`) and 3 for project roles (information manager, compliance and permit auditor, handover specialist) |
| `skills/` | Open Agent Skills (`<name>/SKILL.md`) | 7 focused operational skills for intake, conversion, reconciliation, and monitoring |
| `workflows/` | Deterministic Markdown runbooks | 6 end-to-end procedures (`01` bootstrap through `06` monitor and decide) |
| `hooks/` | `haparchida.hooks/1` + Python stdlib | 4 deterministic lifecycle hooks supporting CLI flags and neutral JSON stdin/stdout |
| `mcp/` | `haparchida.mcp_bundle/1` + standard stdio `mcpServers` | Default MCP configuration (read-only converter servers and the hub inspector) and client-neutral setup guide |

## Connecting to Any Agent Host

Because every file is plain Markdown, JSON, or standard-library Python, you can use this kit with any host:

| Host / Runtime | How to Connect |
|---|---|
| **Any CLI / custom Python loop** | Run `haparchida-aec-orchestrator agent init --to <project>`, read `_orchestrator/agent_settings.json`, pipe JSON events into `haparchida-aec-orchestrator agent hook <event>`, and load `agents/*.md` as system prompts. |
| **Claude Code / Codex / Cursor / Windsurf / Antigravity** | Copy or scaffold `AGENTS.md` into the project root (`agent init --to <project>`), register MCP servers from `agent mcp-config --project <project>`, point skills discovery to `agent_kit/skills/`, and optionally wire host lifecycle hooks to `haparchida-aec-orchestrator agent hook <event>`. |
| **LM Studio / Ollama + MCP client** | Paste the output of `haparchida-aec-orchestrator agent mcp-config --project <project>` into the client's MCP configuration. Keep LLM URLs on loopback (`127.0.0.1`, `::1`, or `localhost`). |

## Verification

```bash
haparchida-aec-orchestrator agent status
haparchida-aec-orchestrator agent validate
python3 -m aec_orchestrator.agent_kit.hooks.safety_and_privacy_guard --self-test
```
