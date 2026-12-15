---
name: aec-project-intake
description: Classify raw AEC project files (.ifc, .ifczip, architectural vector PDF drawings, prose/table/specification PDFs, CDE registers .csv/.tsv/.xlsx/.json/.bcf/.icdd, exported e-mail notes) and route each file to the matching haparchida converter.
---

# AEC Project Intake & Routing

Use this skill at the start of any project ingestion task to separate heterogeneous AEC deliverables cleanly before calling converters.

## Step 1: Probe Installed Tools

```bash
haparchida-aec-orchestrator agent status --project /path/to/project
```

Confirm which converters are installed (`cde-json`, `ifc-json`, `vectorpdf-json`, optional `python3 -m pdf_markdown`). `outlook-markdown` shows as `[USER]`: it is an Outlook macro that the user runs, not a command.

## Step 2: Classify Raw Project Files

Apply deterministic routing from `_orchestrator/agent_settings.json`:

| File Pattern / Signal | Target Converter | Target Output Folder |
|---|---|---|
| `*.ifc`, `*.ifczip` | `ifc-json` (`haparchida-ifc-json`) | `ifc_out/` |
| `*.csv`, `*.tsv`, `*.xlsx`, `*.json` (document registers), `*.bcf`, `*.bcfzip`, `*.icdd`, openCDE JSON, ISO 19650 folder trees | `cde-json` (`haparchida-cde-json`) | `cde_out/` |
| `*.pdf` with CAD drawings (large sheet size, high vector path density, OCG layers, title block / legend / scale bar, plan/section/elevation naming) | `vectorpdf-json` (`haparchida-vectorpdf-json`) | `vectorpdf_out/` |
| `*.pdf` with prose, specifications, standards (DIN/EN/ISO), schedules, slides, or scanned reports | `python3 -m pdf_markdown convert` (`haparchida-pdf-markdown`, optional external) | `pdf_markdown_out/` |
| `*.md` e-mail notes exported by `haparchida-outlook-markdown` (YAML front matter with `subject`, `thread`, `attachments`, tag `outlook`) | none: the user runs the Outlook macro (`OutlookToMarkdown.bas`) on Windows; agents only read the notes | `raw/mail/` |

## Step 3: Resolve Ambiguous PDFs

When unsure whether a `.pdf` is a CAD vector drawing or a prose/table document:
1. If `pdf_markdown` is available, run its read-only inspection (`python3 -m pdf_markdown inspect <file.pdf>`, or the MCP tool `inspect_pdf`) to check whether pages classify as `vector-drawing`.
2. Route `vector-drawing` PDFs to `vectorpdf-json`; route `text`, `table`, `mixed-raster`, `mixed-diagram`, `slide`, `poster`, and `scan` PDFs to `pdf_markdown`.
3. Never run both converters blindly into the same output folder; keep `vectorpdf_out/` and `pdf_markdown_out/` separate.

## Step 4: Output Intake Manifest

Summarize for the user (or coordinator) before mutating files:
- Counts per converter bucket
- Any unrecognized extensions or ambiguous PDFs needing confirmation
- Missing CLIs (if any)
