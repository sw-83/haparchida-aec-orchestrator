# Workflow 01: Workspace Bootstrap (LLM-Neutral)

## Goal

Initialize a clean AEC project workspace with neutral default settings, standard MCP stdio configuration, and `AGENTS.md` without modifying any global or personal AI tool directory.

## Inputs

- Target project directory `<PROJECT_DIR>` containing (or ready to contain) `raw/` inputs.
- Optional flag `--include-pdf-markdown` if the optional external `haparchida-pdf-markdown` (AGPL-3.0-only) package is installed and desired.

## Steps

1. **Scaffold neutral agent settings and MCP config:**
   ```bash
   haparchida-aec-orchestrator agent init --to /path/to/project
   ```
   (Add `--include-pdf-markdown` only if opting into external `haparchida-pdf-markdown`.)

2. **Verify installed CLIs and kit integrity:**
   ```bash
   haparchida-aec-orchestrator agent status --project /path/to/project
   haparchida-aec-orchestrator agent validate /path/to/project/_orchestrator/agent_settings.json
   haparchida-aec-orchestrator contract verify
   ```

3. **Run session-start briefing hook:**
   ```bash
   haparchida-aec-orchestrator agent hook session-start --project /path/to/project
   ```

4. **Connect MCP clients (optional):**
   Inspect `/path/to/project/_orchestrator/mcp.json` or print fresh JSON via:
   ```bash
   haparchida-aec-orchestrator agent mcp-config --project /path/to/project
   ```

## Exit Criteria

- `<PROJECT_DIR>/_orchestrator/agent_settings.json` passes `agent validate`.
- `<PROJECT_DIR>/_orchestrator/mcp.json` contains valid `mcpServers` entries scoped to `<PROJECT_DIR>`.
- `<PROJECT_DIR>/AGENTS.md` exists and contains no absolute user home paths or secrets.
