---
name: cde-register-conversion
description: Convert Common Data Environment registers (CSV/XLSX), ISO 19650 folders, BCF archives, openCDE JSON, and ICDD packages using haparchida-cde-json (cde-json) with privacy anonymization and lifecycle tracking.
---

# CDE Register Conversion (`haparchida-cde-json`)

Use this skill to produce a canonical `cde.project/1` lifecycle spine from CDE exports.

## Step 1: Discover Available Vendor Profiles

```bash
cde-json profiles
```

Match each register file to its built-in profile (`PATH:PROFILE`), falling back to `iso19650_generic` when no vendor profile matches.

## Step 2: Run Deterministic Conversion

```bash
cde-json convert \
  --project-id PRJ01 \
  --project-name "Project Name" \
  --register /path/to/project/raw/register.csv:iso19650_generic \
  --phase-template hoai_lp1_lp9 \
  --profile compact \
  --anonymize --anon-salt "$CDE_ANON_SALT" \
  --out /path/to/project/cde_out
```

Optional inputs (repeatable): `--folder`, `--opencde`, `--bcf`, `--icdd`, `--id-map`.

## Step 3: Inspect Results & History

- Read `cde_out/00_project_manifest.json` (or query via the read-only `haparchida-cde-json` MCP tools: `get_project_manifest`, `query_containers`, `get_lifecycle_kpis`).
- Inspect accumulated history with:
  ```bash
  cde-json history --history-dir /path/to/project/cde_out/_history
  ```

## Safety Rules

- `--anonymize` needs the user's own secret salt (`--anon-salt`, for example from an environment variable the user sets); cde-json stops without one. Never invent a salt, and never write it into project files.
- Always enable `--anonymize` when source registers include person names or email addresses and outputs will be shared or fed into cards.
- Do not depend on experimental `--link-workspace` for production multi-tool linking; use `haparchida-aec-orchestrator` card reconciliation instead.
- Validate any emitted `*.card.json` files with `haparchida-aec-orchestrator validate /path/to/project/cde_out`.
