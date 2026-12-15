# Workflow 02: Full Project Ingestion Across the haparchida Series

## Goal

Convert raw AEC inputs (CDE registers, IFC models, vector PDF drawings, and optional prose/spec PDFs) into structured outputs and validate all produced cards.

## Preconditions

- Workspace initialized via `01-workspace-bootstrap.md`.
- Raw files placed under `<PROJECT_DIR>/raw/` (never overwritten by converters).

## Steps

1. **Classify raw inputs (`aec-project-intake`):**
   Separate `.ifc`/`.ifczip`, CDE registers/BCF/openCDE/ICDD, architectural vector drawing `.pdf`s, and non-CAD document `.pdf`s.

2. **Convert CDE registers (`cde-lifecycle-specialist`):**
   ```bash
   cde-json convert \
     --project-id PRJ01 \
     --project-name "Project Name" \
     --register /path/to/project/raw/register.csv:iso19650_generic \
     --phase-template hoai_lp1_lp9 \
     --anonymize --anon-salt "$CDE_ANON_SALT" \
     --out /path/to/project/cde_out
   ```
   `--anonymize` needs your own secret salt (here from an environment variable you set, `CDE_ANON_SALT`); cde-json stops without one. Never write the salt into project files.

3. **Convert IFC models (`ifc-model-specialist`):**
   ```bash
   ifc-json /path/to/project/raw/model.ifc \
     -o /path/to/project/ifc_out/model \
     --profile all \
     --geometry none \
     --json
   ```
   Write each model to its own folder, named after the file: `ifc_out/<model>/` (for example `ifc_out/architecture/`, `ifc_out/plumbing/`). The hub reads every model folder and tags each model with its discipline from the ISO 19650 role code in the file name, or else from the folder name.
   Optional: add `--params /path/to/project/raw/params.json` (`.json`, `.yaml` or `.csv`) to inject vendor-neutral parameters.
   Confirm `roundtrip_summary.verdict` is `PASS_SEMANTIC_LOSSLESS`, or `PASS_BIDIRECTIONAL_LOSSLESS` when a `--params` sidecar was used (ifc-json 0.2.0+).

4. **Convert architectural vector drawing PDFs (`vectorpdf-drawing-specialist`):**
   ```bash
   vectorpdf-json convert /path/to/project/raw/drawings/ \
     --out /path/to/project/vectorpdf_out \
     --history-dir /path/to/project/vectorpdf_history \
     --backend auto \
     --build-library
   ```

5. **Convert non-CAD reports/standards PDFs (optional, `pdf-document-specialist`):**
   ```bash
   python3 -m pdf_markdown convert /path/to/project/raw/docs/ \
     -o /path/to/project/pdf_markdown_out
   ```
   Verify any pages flagged `vector-drawing` are routed to Step 4 instead.

6. **Validate all generated cards & run post-action hook:**
   ```bash
   haparchida-aec-orchestrator validate /path/to/project
   haparchida-aec-orchestrator agent hook post-action --project /path/to/project
   ```
   cde-json, ifc-json and vectorpdf-json write a card next to each output. If only pdf-markdown records or e-mail notes exist, `validate` exits 1 with `no card files found`; that is expected, because `sync` builds those cards itself.

## Exit Criteria

- Every converter completes cleanly with audit metrics recorded.
- All `*.card.json` files pass `validate` with zero privacy or schema errors.
- Raw input files remain unmodified.
