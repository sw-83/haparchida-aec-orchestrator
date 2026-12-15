# Neutral MCP Configuration Guide (`haparchida.mcp_bundle/1`)

The `haparchida-*` series uses standard **Model Context Protocol (MCP) stdio** servers so any MCP-compatible host (LM Studio, Claude Desktop, Claude Code, Cursor, Windsurf, OpenWebUI, Antigravity, or custom Python MCP clients) can inspect project outputs with zero vendor lock-in.

## Default Security Posture

- **Read-only by default:** The default bundle enables `haparchida-cde-json`, `haparchida-vectorpdf-json` and the hub inspector `haparchida-aec-orchestrator`. All three are Apache-2.0 and scoped to the project; the two converter servers are strictly read-only, and the inspector writes only after the user confirms.
- **Optional external `haparchida-pdf-markdown`:** Disabled by default because it is separately licensed under `AGPL-3.0-only` and includes a file-writing tool (`convert_pdf`). Opt in explicitly with `--include-pdf-markdown` when you have installed it in your Python environment.
- **Hub inspector (`haparchida-aec-orchestrator mcp --project <dir>`):** Enabled by default; needs the extra `mcp` (see [Installing the MCP SDK](#installing-optional-mcp-sdk); MCP spec 2026-07-28). Reads are read-only. `record_decision` and `run_converter` write only after the user confirms (the host asks, or the user clicks Confirm in the dashboard App). See `workflows/06-monitor-and-decide.md`.
- **`haparchida-ifc-json`:** Operates as a deterministic CLI (`ifc-json`); agents read its generated `00_manifest.json`, `*.compact.json`, `_graph/`, and Markdown Atlas directly.

## Render a Ready-to-Use `mcpServers` Config

```bash
# Default Apache-2.0 bundle (cde-json + vectorpdf-json + the hub inspector)
haparchida-aec-orchestrator agent mcp-config --project /path/to/project

# Include optional external haparchida-pdf-markdown (AGPL-3.0-only)
haparchida-aec-orchestrator agent mcp-config --project /path/to/project --include-pdf-markdown
```

The output is standard `{"mcpServers": { ... }}` JSON:

```json
{
  "mcpServers": {
    "haparchida-cde-json": {
      "command": "cde-json",
      "args": ["mcp", "--output-dir", "/path/to/project/cde_out"]
    },
    "haparchida-vectorpdf-json": {
      "command": "vectorpdf-json",
      "args": [
        "mcp",
        "--out",
        "/path/to/project/vectorpdf_out",
        "--history-dir",
        "/path/to/project/vectorpdf_history"
      ]
    },
    "haparchida-aec-orchestrator": {
      "command": "haparchida-aec-orchestrator",
      "args": ["mcp", "--project", "/path/to/project"]
    }
  }
}
```

## Installing Optional MCP SDK

Each server requires the optional `mcp` Python SDK in the environment where its CLI runs:

```bash
# The packages are on GitHub, not on PyPI: install each one from its downloaded folder.
pip install -e "/path/to/haparchida-cde-json[mcp]"
pip install -e "/path/to/haparchida-vectorpdf-json[mcp]"       # mcp>=1.20,<2
pip install -e "/path/to/haparchida-aec-orchestrator[mcp]"     # the inspector, mcp>=2.3,<3
# Optional external AGPL-3.0-only package haparchida-pdf-markdown:
# pip install "mcp>=1.27,<2"
```

The hub and `haparchida-vectorpdf-json` need different major versions of the SDK, so give each its own virtual environment.

## The hub inspector (`haparchida-inspector`)

| MCP part | What it gives |
|---|---|
| Resources | `haparchida://status`, `haparchida://questions`, `haparchida://decisions`, `haparchida://series/{tool}/summary`, `haparchida://series/{tool}/file/{+path}` (text outputs, bounded, inside the project) |
| Read-only tools | `get_status`, `list_open_questions`, `get_question`, `list_decisions`, `list_outputs`, `read_output`, `get_history`, `list_runs`, `get_run` |
| Registry tools (read-only, after `sync`) | `get_entity`, `find_entities`, `trace_artifact` (where a file went), `get_claims` (every claim with its provenance), `query_issues` (BCF issues), `query_validations` (IDS, LOIN and SHACL results), `get_decision_graph` (questions, evidence, proposals and decisions), `search_claims` |
| Confirmed tools | `record_decision` (the user's answer to an open question), `run_converter` (returns a run handle `R-…`; poll `get_run`) |
| MCP App | `show_dashboard` opens `ui://haparchida/dashboard.html` (status board, open questions with answer buttons, charts, decision log); the app-only tool `dashboard_record_decision` saves an answer after the user's Confirm click |
| Prompts | one per skill (`aec-project-intake`, `cde-register-conversion`, `ifc-model-conversion`, `vectorpdf-drawing-conversion`, `pdf-document-conversion`, `orchestrator-reconcile`, `orchestrator-monitor`) and `aec-orchestrator-coordinator` |

Confirmation uses the multi round-trip `input_required` result of MCP 2026-07-28. A host that cannot ask the user gets a refusal with the command for the user to run. Converter commands come only from `_orchestrator/agent_settings.json` and the fixed recipes in `defaults/converter_runs.json`; outlook-markdown is never run, pdf-markdown only when `mcp.include_optional_pdf_markdown` is true, and `mcp.hub.allow_runs: false` switches runs off.
