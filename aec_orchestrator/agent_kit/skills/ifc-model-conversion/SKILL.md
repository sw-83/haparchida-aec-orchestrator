---
name: ifc-model-conversion
description: Convert IFC4 and IFC2X3 OpenBIM models using haparchida-ifc-json (ifc-json) into compact JSON, Light/Strict ifcJSON, per-storey slices, BOT graph CSVs, RAG chunks, and Markdown Atlas with reverse round-trip verification.
---

# IFC Model Conversion (`haparchida-ifc-json`)

Use this skill to convert `.ifc` or `.ifczip` files into deterministic AI-readable JSON and verify round-trip semantic integrity.

## Step 1: Run Conversion with Round-Trip Audit

```bash
ifc-json /path/to/project/raw/model.ifc \
  -o /path/to/project/ifc_out/model \
  --profile all \
  --geometry none \
  --json
```

Write each model to its own folder `ifc_out/<model>/` (one folder per IFC file: architect, structure, MEP, …), so several models of one project sit side by side and the hub reads each one.
Use `--geometry placement` or `--geometry bbox --max-bbox-elements 500` only when spatial bounding proxies are explicitly needed.
Add `--params <file.json|.yaml|.csv>` to inject vendor-neutral parameters (ifc-json 0.2.0+); parameters with `sync_to_ifc: true` are written back into the reconstructed IFC and checked by the audit.

## Step 2: Verify Audit Verdicts

Inspect the JSON summary printed by `ifc-json` and `ifc_out/<model>/00_manifest.json`:
1. Confirm `comparison_summary.property_match_rate` and `total_diffs`.
2. Confirm `roundtrip_summary.verdict` is `PASS_SEMANTIC_LOSSLESS`, or `PASS_BIDIRECTIONAL_LOSSLESS` when a `--params` sidecar was used (ifc-json 0.2.0+) and check `total_errors_recorded`.
3. Inspect storey names, elevations, and `IfcSpace` quantities in `ifc_out/<model>/` (Markdown Atlas or `*.compact.json`).

## Safety Rules

- Never alter raw `value` fields in `*.compact.json`; reverse JSON -> IFC round-trip depends on raw model units.
- Note that strict ifcJSON omits geometry/presentation entities unless `--strict-include-geometry` is passed (counted in `omittedEntitySummary`).
- Validate any emitted `*.card.json` files with `haparchida-aec-orchestrator validate /path/to/project/ifc_out`.
