# Changelog

All notable changes to `haparchida-aec-orchestrator` are listed here. Versions follow [Semantic Versioning](https://semver.org/).

## Unreleased

### Added
- Zenodo DOI `10.5281/zenodo.25223991` (all versions) in `CITATION.cff` and as a badge in the README. Version 0.1.0 has the DOI `10.5281/zenodo.25223992`.

### Changed
- README: the picture of the series analysis page links to its folder.

## 0.1.0 (2026-12-15)

First public release.

### Card contract
- `haparchida.card/1` (`aec_orchestrator/contract/`): JSON Schemas for cards and for the registry context, the specification `CARD_SPEC.md`, an English vocabulary with EN, DE, NL, FR, IT, ES, Nordic and PL aliases, seven role-code packs (`uk_na_2018` follows the UK National Annex to ISO 19650-2; the others are based on national standards and practice), area standards, vertical datums and the claim-key registry. The format is frozen with this release.
- `card_check.py` (standard library only): validation, IDs, hashing, privacy checks, and shared parsers for levels, elevations, numbers, scales, dates and ISO 19650 names.
- `KIT.sha256` pins the kit. cde-json, ifc-json and vectorpdf-json carry byte-identical copies; `contract check` compares them.

### Registry
- `sync <project>` reads the converters' cards, links files to CDE containers (by hash, container ID and revision, or file name), groups storeys and rooms, compares the claims, and writes `registry.json`, `events.jsonl`, `decision_graph.json` and `_status.md` to `_orchestrator/`. A second run on unchanged files adds no events. An advisory lock keeps two runs apart.
- Disagreements become open questions; the orchestrator never chooses between two confident sources. Question kinds include registry conflicts, ambiguous or possible matches, changed content, identical files, storey levels, rooms with the same number on another storey, duplicate property sets, status history, georeferencing mismatches and failed validations.
- Multi-building models, IFC 4.3 facilities, and rooms kept apart from MEP spaces.
- Adapters build cards for pdf-markdown records, outlook-markdown notes and IDS, LOIN and SHACL reports, and for converter outputs without a card.
- `project_profile.json` (optional): role-code pack, phase template, storey numbering, area standard, vertical datum, container-ID pattern and role overrides.
- `export`: ISO 21597 ICDD archive and BOT/ICDD JSON-LD.

### Inspector
- `monitor`, `questions` and `decide`, an append-only decision log, an offline HTML dashboard, and a history for the charts.
- MCP server `mcp --project <dir>` (extra `mcp`, `mcp>=2.3,<3`) with 21 tools, resources, one prompt per skill, and the dashboard as an MCP App. Answers and converter runs are written only after the user confirms. A run whose server stopped is marked `aborted`.

### Local AI (opt-in)
- `sync --llm lmstudio|ollama|openai` asks a model on this computer (loopback addresses only) to propose level codes, matches between rooms and IFC spaces, or disciplines. Fixed checks test every proposal. A proposal stays at low confidence, and is not used by the export or by `--context`, until the user approves it. `proposals.jsonl` records the model, the prompt hash and the check results.

### Agent kit
- Vendor-neutral kit (`aec_orchestrator/agent_kit/`, `AGENTS.md`): 8 agents, 7 skills, 6 workflows, 4 standard-library hooks, default settings with a JSON Schema, and an MCP configuration. Commands `agent status|validate|init|mcp-config|hook`.

### Benchmark
- `bench`: `GLD01_EU`, a synthetic project with two buildings and ten planted errors; the score is deterministic.

### Privacy
- Cards, registries and logs are checked for absolute paths and e-mail addresses. A name hash is written only when the project sets its own secret `provenance_salt`; otherwise only the role is kept.

### Documentation
- README, reference, step-by-step diagrams, the standards and testing page, a recorded test run on the open Duplex Apartment data, and an offline page with the structure and static analysis of the six repositories (`docs_repository_visualisation/`).
