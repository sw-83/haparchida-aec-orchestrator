---
name: vectorpdf-drawing-conversion
description: Convert architectural vector drawing PDFs using haparchida-vectorpdf-json (vectorpdf-json) into vectorpdf.drawing/1 JSON, Markdown briefings, cross-sheet libraries, and revision diffs with loopback-only AI safeguards.
---

# Vector PDF Drawing Conversion (`haparchida-vectorpdf-json`)

Use this skill for CAD/BIM architectural drawing PDFs (floor plans, sections, elevations, details).

## Step 1: Convert Drawings & Build Cross-Sheet Library

```bash
vectorpdf-json convert /path/to/project/raw/drawings/ \
  --out /path/to/project/vectorpdf_out \
  --history-dir /path/to/project/vectorpdf_history \
  --backend auto \
  --build-library
```

Pass `--opencde-meta <sidecar.json>` if a buildingSMART openCDE metadata sidecar is available.

## Step 2: Inspect Revisions & Diffs

```bash
vectorpdf-json history --history-dir /path/to/project/vectorpdf_history --json
vectorpdf-json diff /path/to/older.pdf /path/to/newer.pdf --backend auto
```

Or query converted outputs through the read-only `haparchida-vectorpdf-json` MCP tools (`list_plans`, `get_plan_summary`, `query_legend`, `query_rooms`, `get_revision_timeline`, `diff_revisions`).

## Safety Rules

- Keep `--llm-assist` OFF by default. If explicitly requested, allow ONLY loopback URLs (`http://127.0.0.1:...`, `http://localhost:...`, `http://[::1]:...`).
- Do not route non-CAD text reports or multi-page specifications here; send those to `pdf-document-conversion`.
- Validate any emitted `*.card.json` files with `haparchida-aec-orchestrator validate /path/to/project/vectorpdf_out`.
