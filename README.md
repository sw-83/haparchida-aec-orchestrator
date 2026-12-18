# haparchida-aec-orchestrator

Connects the haparchida AEC converters, so that what each one found in a project (CDE register, drawings, IFC model, reports, e-mails) becomes one project registry, and every disagreement becomes a question for you.

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25223991.svg)](https://doi.org/10.5281/zenodo.25223991)

> **Status:** 0.2.0 (2026-12-18). An early version: it is tested with synthetic projects and open sample models, on macOS only, and not yet on real project data (see [what is and is not tested](docs/standards-and-testing.md)). Developed with AI assistance. Licensed under **Apache-2.0** (see [LICENSE](./LICENSE) and [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md)).

---

## Overview

### What it does

- **Builds one project registry.** `sync` reads what every converter wrote and records each container, revision, storey and room once (with multi-building / IFC 4.3 facility scope, architectural room vs. MEP space separation, cross-storey room matching and federated georeferencing checks), keeping every value and the file it came from.
- **Links files to CDE containers** by file hash, container ID and revision, or file name, in that order (including non-ISO attachment filenames such as handover/COBie documents). It asks you when a match is not unique.
- **Turns disagreements into open questions.** When the register says "Published" and the drawing's title block says "Shared", or two IFC models declare different CRS/vertical datums, it does not choose. It shows both values with their sources, and you decide.
- **Keeps a log of your decisions.** Every answer is appended to `_orchestrator/decisions.jsonl` (with optional `actor_role`, `rationale_code` and `evidence_refs`); the next `sync` applies it. Nothing is overwritten silently.
- **Adapts to European ISO 19650 projects.** An optional `_orchestrator/project_profile.json` selects a national role-code pack (`generic`, `uk_na_2018`, `de_din_spec_91391`, `at_oenorm_a6241`, `ch_sia_2051`, `fr_xp_p07_150`, `nl_ils`), phase-gate template (`iso19650_gates` default), storey numbering convention, area standard, vertical datum and custom container-ID regex.
- **Shows what the e-mails say, for information only.** When haparchida-outlook-markdown has read the project's mails, a question shows dated statements about the same drawing, and a decision shows when a newer mail says something else. Mails never open, answer or count as a question.
- **Shows where the project stands:** each converter's status, the open questions, your decisions and charts, on the command line, as an offline HTML page, or inside an AI assistant through its MCP server.
- **Lets any AI assistant drive the series** through a vendor-neutral agent kit (skills, agents, workflows, safety hooks, MCP configuration).

```text
Waiting for you: 4            oldest wait 329 days

! Q-d1b31343  vectorpdf-json · revision mismatch
  PRJ01-ARC-B1-01-GR-0101: file name and title block give different revisions
  File name    C   (file name)
  Title block  B   (title block)
  [File name: C] [Title block: B] [Enter your own value] [Dismiss]
```

### When to use it

| You have or want | Use |
|---|---|
| One kind of file (a register, a model, drawings, PDFs, e-mails) to turn into AI-readable files | the matching converter on its own; the orchestrator is not needed |
| Outputs of several converters for one project, and the question whether register, drawings and model agree | `sync`, then `questions` and `decide` |
| A quick view of what waits for your decision, or a dashboard to share | `monitor`, or `monitor --html` |
| An AI assistant that runs the converters and reports back, without touching private data or cloud AI | the agent kit (`agent init`) and the MCP server (`mcp`) |
| Values chosen automatically when sources disagree | not this tool: it never chooses, it asks you |

### Commands, MCP tools and skills

<!-- usage-table:start -->
| To do this | Command | MCP tool | Agent kit |
|---|---|---|---|
| Prepare a project folder for an AI assistant | `agent init --to <project>`<br>`agent mcp-config --project <project>` | — | `01-workspace-bootstrap` (workflow)<br>`aec-orchestrator-coordinator` (agent) |
| Check the kit and which converters are installed | `agent status --project <project>`<br>`agent validate` | — | `aec-orchestrator-coordinator` (agent) |
| Send each raw file to the right converter | the converters' own commands | — | `aec-project-intake` (skill)<br>`02-full-project-ingestion` (workflow) |
| Build the project registry from all converter outputs (or opt-in local AI) | `sync <project> --llm off`<br>`sync <project> --llm lmstudio` | — | `orchestrator-reconcile` (skill)<br>`03-reconcile-and-resolve-conflicts` (workflow)<br>`04-local-ai-adjudication` (workflow) |
| Export the reconciled registry to ISO 21597 ICDD or BOT/ICDD JSON-LD | `export <project> --format icdd --out <file>`<br>`export <project> --format jsonld --out <file>` | — | `handover-aim-dbl-specialist` (agent) |
| Run the European Golden Benchmark (GLD01_EU) | `bench --llm off --json` | — | `compliance-and-permit-auditor` (agent) |
| See the state of every converter and what waits for you | `monitor --project <project>`<br>`monitor --project <project> --html <file>` | `get_status`<br>`show_dashboard`<br>`get_history` | `orchestrator-monitor` (skill)<br>`06-monitor-and-decide` (workflow) |
| List the open questions | `questions --project <project>` | `list_open_questions`<br>`get_question` | `orchestrator-monitor` (skill) |
| Answer an open question | `decide --project <project> <Q-id> --value <value>`<br>`decide --project <project> <Q-id> --dismiss` | `record_decision`<br>`dashboard_record_decision`<br>`list_decisions` | `orchestrator-monitor` (skill) |
| Look up containers, storeys, rooms, BCF issues, validations and decision provenance | — | `get_entity`<br>`find_entities`<br>`trace_artifact`<br>`get_claims`<br>`query_issues`<br>`query_validations`<br>`get_decision_graph`<br>`search_claims` | `orchestrator-reconcile` (skill)<br>`information-manager-ilc` (agent)<br>`compliance-and-permit-auditor` (agent) |
| Read the converters' outputs from an assistant | — | `list_outputs`<br>`read_output` | `orchestrator-monitor` (skill) |
| Run a converter from an assistant, after you confirm | `mcp --project <project>` | `run_converter`<br>`get_run`<br>`list_runs` | `orchestrator-monitor` (skill) |
| Check card files and the shared contract kit | `validate <cards>`<br>`contract verify`<br>`contract check --repo <repo>` | — | `orchestrator-reconcile` (skill)<br>`05-contract-kit-maintenance` (workflow) |
| Guard an assistant's actions (local AI only, no private data in cards) | `agent hook pre-action --url <url>`<br>`agent hook session-start --project <project>` | — | `safety_and_privacy_guard` (hook)<br>`session_briefing` (hook) |

Commands start with `haparchida-aec-orchestrator`. Skills, agents, workflows and hooks are in [`aec_orchestrator/agent_kit/`](aec_orchestrator/agent_kit/); start with [`AGENTS.md`](AGENTS.md). Tools that write (`record_decision`, `dashboard_record_decision`, `run_converter`) act only after you confirm.
<!-- usage-table:end -->

How the parts fit together, the agent kit, the inspector and the output files in detail: [docs/reference.md](docs/reference.md). A one-page picture ([SVG](docs/overview.svg), [PNG](docs/overview.png)) and step-by-step diagrams are in [docs/how-it-works.md](docs/how-it-works.md). Supported standards, and what was tested: [docs/standards-and-testing.md](docs/standards-and-testing.md). Offline 6-repository structure and static analysis (2D Dependency Star Map & 3D Data-Flow Layers L0–L6): [docs_repository_visualisation/README.md](docs_repository_visualisation/README.md) ([static snapshot](docs_repository_visualisation/series_analysis_snapshot.png), [interactive `index.html`](docs_repository_visualisation/index.html)).

### The haparchida series

| Converter | Converts | Version | License |
|---|---|---|---|
| [`haparchida-cde-json`](https://github.com/sw-83/haparchida-cde-json) | CDE registers, ISO 19650 folders, BCF, openCDE, ICDD | 0.3.0 ([DOI](https://doi.org/10.5281/zenodo.24955181)) | Apache-2.0 |
| [`haparchida-ifc-json`](https://github.com/sw-83/haparchida-ifc-json) | IFC models, with optional vendor-neutral parameters | 0.4.0 ([DOI](https://doi.org/10.5281/zenodo.24953387)) | Apache-2.0 |
| [`haparchida-vectorpdf-json`](https://github.com/sw-83/haparchida-vectorpdf-json) | Vector PDF drawings | 0.3.0 ([DOI](https://doi.org/10.5281/zenodo.24952017)) | Apache-2.0 |
| [`haparchida-pdf-markdown`](https://github.com/sw-83/haparchida-pdf-markdown) | Non-CAD PDF reports, standards, specifications, tables (optional, run separately) | 0.9.2 | AGPL-3.0-only |
| [`haparchida-outlook-markdown`](https://github.com/sw-83/haparchida-outlook-markdown) | E-mails from exported Outlook archives as Markdown notes, and what they say about a drawing (optional; run by the user) | 0.11.0 ([DOI](https://doi.org/10.5281/zenodo.24875145)) | MIT |
| `haparchida-dms_ecm-json` | Optional future external repository for DMS/ECM exports (excluded from this release) | optional future external | — |

<!-- series-map:start -->
`haparchida-aec-orchestrator` is part of the six-repository `haparchida` AEC series (with `haparchida-dms_ecm-json` noted as an optional future external repository). They share no code: each one reads its own inputs and writes plain files (including `haparchida.card/1` cards) that the others can read. Solid lines are implemented; dashed lines mark optional future external extensions.

```mermaid
flowchart LR
    PDFMD["haparchida-pdf-markdown<br/>reports and standards"]
    VPDF["haparchida-vectorpdf-json<br/>vector drawings"]
    IFC["haparchida-ifc-json<br/>IFC models"]
    OUTLOOK["haparchida-outlook-markdown<br/>e-mails (Outlook archives)"]
    CDE["haparchida-cde-json<br/>CDE registers"]
    DMS["haparchida-dms_ecm-json<br/>optional future external repo"]
    CARDS["native cards<br/>haparchida.card/1"]
    ADAPTER["hub adapters<br/>PDF / mail / IDS / SHACL"]
    HUB["haparchida-aec-orchestrator<br/>registry, export, bench, local AI"]
    CTX("--context feedback<br/>cde, ifc, vectorpdf")
    PDFMD -- "vector-drawing pages" --> VPDF
    CDE & IFC & VPDF --> CARDS
    PDFMD & OUTLOOK --> ADAPTER
    CARDS --> HUB
    ADAPTER --> HUB
    DMS -.-> HUB
    HUB --> CTX
    classDef me fill:#dbe4ff,stroke:#3b5bdb,stroke-width:3px
    classDef dev fill:#f8f9fa,stroke:#868e96,stroke-dasharray:5 5
    classDef step fill:#ffffff,stroke:#adb5bd
    class DMS dev
    class CARDS,ADAPTER,CTX step
    class HUB me
```

How `haparchida-aec-orchestrator` relates to the others:

| With | What flows | State |
|---|---|---|
| [`haparchida-cde-json`](https://github.com/sw-83/haparchida-cde-json) | cde-json writes its own `haparchida.card/1` bundle card (containers, revisions, BCF issues), evaluates ISO 19650-4 5C MIDP (`--midp`), and reads `_orchestrator/registry.json` back with `--context` | implemented |
| [`haparchida-ifc-json`](https://github.com/sw-83/haparchida-ifc-json) | ifc-json writes its own `haparchida.card/1` file card (model, georef, facilities, storeys, spaces, bSDD URIs) and reads `_orchestrator/registry.json` back with `--context` | implemented |
| [`haparchida-vectorpdf-json`](https://github.com/sw-83/haparchida-vectorpdf-json) | vectorpdf-json writes its own `haparchida.card/1` file card (title block, rooms, elevations, area basis) and reads `_orchestrator/registry.json` back with `--context` | implemented |
| [`haparchida-pdf-markdown`](https://github.com/sw-83/haparchida-pdf-markdown) | the orchestrator's adapter reads the document records; its agent kit can call pdf-markdown as a separate program (no code copied) | implemented |
| [`haparchida-outlook-markdown`](https://github.com/sw-83/haparchida-outlook-markdown) | the orchestrator's adapter reads the container IDs named in the exported e-mail notes; `questions` and `monitor` show its mail background beside a question or decision | implemented |
| `haparchida-dms_ecm-json` | optional future external repository for DMS/ECM exports (excluded from this series release) | optional future external |
<!-- series-map:end -->

#### Series Architecture & 6-Repository Static Analysis Snapshot

[![haparchida AEC Series — Architecture and 6-Repository Static Analysis Snapshot](docs_repository_visualisation/series_analysis_snapshot.png)](https://github.com/sw-83/haparchida-aec-orchestrator/tree/main/docs_repository_visualisation)

| Scope | Direct links |
|---|---|
| **All 6 repositories** | [`haparchida-aec-orchestrator`](https://github.com/sw-83/haparchida-aec-orchestrator) · [`haparchida-cde-json`](https://github.com/sw-83/haparchida-cde-json) · [`haparchida-ifc-json`](https://github.com/sw-83/haparchida-ifc-json) · [`haparchida-vectorpdf-json`](https://github.com/sw-83/haparchida-vectorpdf-json) · [`haparchida-pdf-markdown`](https://github.com/sw-83/haparchida-pdf-markdown) · [`haparchida-outlook-markdown`](https://github.com/sw-83/haparchida-outlook-markdown) |
| **Hub main folders** | [`aec_orchestrator/contract/`](aec_orchestrator/contract/) · [`aec_orchestrator/sync/`](aec_orchestrator/sync/) · [`aec_orchestrator/adapters/`](aec_orchestrator/adapters/) · [`aec_orchestrator/agent_kit/`](aec_orchestrator/agent_kit/) · [`docs/`](docs/) · [`docs_repository_visualisation/`](docs_repository_visualisation/) |

For the full interactive offline page (2D Dependency Star Map, 3D Data-Flow Layers L0–L6, and filterable repository diagnosis), download [`haparchida-aec-orchestrator`](https://github.com/sw-83/haparchida-aec-orchestrator) and open [`docs_repository_visualisation/index.html`](docs_repository_visualisation/index.html) in a browser.

---

## Package Structure

```text
haparchida-aec-orchestrator/
├── AGENTS.md                     # Vendor-neutral entrypoint for AI coding and AEC agents
├── README.md
├── LICENSE                       # Apache License, Version 2.0
├── THIRD_PARTY_NOTICES.md        # Dependency, standard and test-data attributions
├── CITATION.cff                  # Citation metadata (CFF 1.2.0)
├── CHANGELOG.md                  # Version history
├── SECURITY.md                   # Security and privacy notes
├── .env.example                  # Empty placeholders for the optional local AI settings
├── pyproject.toml                # Package metadata (Apache-2.0, no runtime dependencies; extras `mcp` and `dev`)
├── docs/
│   ├── how-it-works.md           # Diagrams: project round trip, inside `sync`, agent kit, inspector
│   ├── standards-and-testing.md  # Supported standards, tested and not tested
│   ├── test-results.md           # A recorded test run on the open Duplex Apartment data
│   ├── examples/                 # Example of a registry context file
│   ├── reference.md              # Details: agent kit, inspector, contract kit, output files, link tiers
│   ├── overview.svg              # One-page overview picture (vector)
│   └── overview.png              # The same overview as a raster image
├── docs_repository_visualisation/ # Offline 6-repository structure & static analysis (snapshot SVG/PNG + interactive HTML)
├── aec_orchestrator/
│   ├── cli.py                    # Command-line interface (`contract`, `validate`, `sync`, `export`, `bench`, `agent`, `monitor`, `questions`, `decide`, `mcp`)
│   ├── export.py                 # ISO 21597 `.icdd` archive and W3C BOT/ICDD JSON-LD exporter
│   ├── lock.py                   # Cross-process advisory lock (`_orchestrator/.sync.lock`)
│   ├── kit_tools.py              # Kit maintenance: hash, verify, export, check the converter copies
│   ├── agent_tools.py            # Neutral agent kit CLI engine (status, init, validate, mcp-config, hook)
│   ├── contract_pin.py           # Expected hash of the contract kit
│   ├── project_profile.py        # Loader and validator for `_orchestrator/project_profile.json`
│   ├── adapters/                 # Hub adapters (fallback + PDF/Outlook + IDS/LOIN/SHACL validation reports)
│   ├── adjudicate/               # Opt-in local AI adjudication (levels, rooms, disciplines; deterministic verifier, proposals.jsonl)
│   ├── bench/                    # European Golden Benchmark (`GLD01_EU`) generator, expected results (`spec_v1.json`) and scorer
│   ├── llm/                      # Pure-stdlib loopback-only OpenAI-compatible client (Apache-2.0)
│   ├── mcp_contract.py           # Layer 2: transport-agnostic AEC Query & Action Contract
│   ├── mcp_server.py             # Layer 1: inspector MCP server (21 tools, optional extra `mcp`)
│   ├── monitor/                  # Read-only collectors, open questions, decision log, AI oversight dashboard
│   ├── sync/                     # sync: discover, link tiers, storeys, spaces, reconcile, registry, decision_graph, events, _status.md
│   ├── contract/                 # The card contract kit, copied byte for byte into every converter
│   └── agent_kit/                # Public LLM-neutral agent package (defaults, 8 agents, hooks, MCP, 7 skills, 6 workflows)
├── benchmarks/golden/            # Readable copy of the benchmark specification
└── tests/                        # Kit, parser, card-validation, agent-kit, hook, CLI, monitor and MCP tests
```

---

## Data Schema & Output Format

Everything the orchestrator writes goes to `<project folder>/_orchestrator/`. It never changes the converters' files.

| File | Written by | Content |
|---|---|---|
| `registry.json` | `sync` | `haparchida.registry/1`: one entity per container, revision, storey, space, BCF `issue` and `validation_check`, with claims, provenance and resolved state |
| `decision_graph.json` | `sync` | `haparchida.decision_graph/1`: links questions -> evidence claims -> AI proposals -> human decisions (with supersession chain) -> affected entities |
| `proposals.jsonl` | `sync --llm ...` | `haparchida.proposal/1`: append-only log of local AI proposals with model, prompt hash and check results (cached by `(input_sha256, model)`); a proposal counts only after you approve it |
| `events.jsonl` | `sync` | `haparchida.event/1`: append-only log of cards, links, questions and applied decisions; a rerun on unchanged files appends nothing |
| `_status.md` | `sync` | the open questions with both values and the `decide` command, unmatched files, stale cards, coverage |
| `decisions.jsonl` | `decide`, or a confirmed answer in an assistant | `haparchida.decision/1`: your answers, append-only (optional `actor_role`, `rationale_code`, `evidence_refs`) |
| `project_profile.json` | user (optional) | `haparchida.project_profile/1`: national role-code pack, phase template, storey convention, area standard, vertical datum and container-ID regex |
| `monitor_history.jsonl` | `monitor`, `decide` | one point per change, for the charts |
| `runs.jsonl` | a confirmed converter run | `haparchida.run/1`: what ran, when, and the result (`aborted` when its server stopped) |

The converters (`haparchida-cde-json`, `haparchida-ifc-json`, `haparchida-vectorpdf-json`) write native **cards** (`haparchida.card/1`) directly next to their outputs and can read `_orchestrator/registry.json` back non-destructively with `--context`. Hub adapters remain active for `pdf-markdown`, `outlook-markdown`, and IDS/LOIN/SHACL validation reports (`validation_out/`), and as fallback when native cards are absent. The card contract, link tiers and key states are described in [docs/reference.md](docs/reference.md) and [`CARD_SPEC.md`](aec_orchestrator/contract/CARD_SPEC.md).

---

## Quickstart & Usage

**Install** (Python 3.10+, no runtime dependencies):

```bash
pip install -e .            # the orchestrator
pip install -e ".[mcp]"     # optional: the MCP server (mcp>=2.3,<3)
pip install -e ".[dev]"     # optional: jsonschema for the reference-validator tests
```

**Reconcile a project** whose folder holds the converters' outputs (`cde_out/`, `ifc_out/`, `vectorpdf_out/`, …):

```bash
haparchida-aec-orchestrator sync /path/to/project --llm off       # writes _orchestrator/registry.json, events.jsonl, _status.md
haparchida-aec-orchestrator questions --project /path/to/project  # what waits for you
haparchida-aec-orchestrator decide --project /path/to/project Q-1a2b3c4d --value B --note "title block checked"
haparchida-aec-orchestrator sync /path/to/project --llm off       # applies your answer
```

**See the state of the project:**

```bash
haparchida-aec-orchestrator monitor --project /path/to/project
haparchida-aec-orchestrator monitor --project /path/to/project --html /path/to/project/_orchestrator/inspector.html
```

**Set up an AI assistant** (any vendor) for the project:

```bash
haparchida-aec-orchestrator agent init --to /path/to/project       # agent_settings.json, mcp.json, AGENTS.md
haparchida-aec-orchestrator agent mcp-config --project /path/to/project
haparchida-aec-orchestrator agent status --project /path/to/project
haparchida-aec-orchestrator mcp --project /path/to/project         # the MCP server over stdio
```

**Maintain the card contract and run the tests:**

```bash
haparchida-aec-orchestrator contract verify                 # check the canonical kit
haparchida-aec-orchestrator contract export --to ../haparchida-ifc-json/ifc_json/contract
haparchida-aec-orchestrator contract check --repo ../haparchida-cde-json ../haparchida-ifc-json ../haparchida-vectorpdf-json
haparchida-aec-orchestrator validate path/to/cards/
python3 -m unittest discover -s tests -v
```

Exit codes of `sync`: 0 done, 2 configuration or unreachable local LLM error, 3 open questions left with `--fail-on-conflicts`.

---

## Methodology, Provenance & Privacy

- **Provenance:** every claim names the tool and version that produced it, the hash of its source file, the rule used and the evidence. Observed values are never overwritten; the resolved value is a separate view.
- **Conflicts:** when two confident claims from different sources disagree, the orchestrator does not choose. The conflict becomes an open question for a person.
- **Privacy:** cards never contain absolute paths, e-mail addresses or raw names of people; `validate` rejects absolute paths and e-mail addresses. Organizational and contractual accountability is preserved through a two-tier provenance model (`provenance.originator_org`, `provenance.contractual_role`, `provenance.approval_authority` and a salted `provenance.actor_hash` such as `role:appointing_party#<hash>`, written only when the project sets its own `provenance_salt`). The orchestrator runs locally, makes no network calls unless you turn on local AI, and has no runtime dependencies (the MCP server needs the optional `mcp` package). The dashboard page loads nothing from the network. Decision notes, roles and evidence refs with e-mail addresses or home paths are refused. Local AI is off by default (`--llm off`) and accepts only servers on loopback (LM Studio, Ollama, other OpenAI-compatible servers); its proposals stay at low confidence until you approve them; see [`.env.example`](./.env.example).
- **Test data:** the test cards are synthetic or use public identifiers of the FZK-Haus sample model; the model file itself is not included (see [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md)).
- **Test results:** a recorded run on the open Duplex Apartment data with the outputs of all converters (every workflow, `sync`, the questions, the hooks and the MCP tools) is in [docs/test-results.md](./docs/test-results.md).

---

## License & Attribution

Licensed under the **[Apache License, Version 2.0](LICENSE)** (`SPDX-License-Identifier: Apache-2.0`).

The referenced standards and the test data are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). See [CHANGELOG.md](CHANGELOG.md) for the version history.

---

## Citation, Security & Contributing

- **Citation:** use GitHub's **Cite this repository** button (based on [`CITATION.cff`](CITATION.cff)) or cite DOI [`10.5281/zenodo.25223991`](https://doi.org/10.5281/zenodo.25223991), which covers all versions.
- **Security & privacy reporting:** see [`SECURITY.md`](SECURITY.md).
- **Issues & contributions:** bug reports and pull requests are welcome through GitHub Issues. Please never attach confidential project files; use synthetic cards. Run `python3 -m unittest discover -s tests` before opening a pull request.

---

## Roadmap

**Released in 0.1.0**

| Part | Content |
|---|---|
| Card contract | `haparchida.card/1`: schemas, vocabulary, seven role-code packs, validator. The format is frozen with this release; a breaking change gets a new name (`/2`). |
| `sync` | Registry, link tiers, open questions, BCF issues, IDS/LOIN/SHACL reports, ICDD and BOT JSON-LD export |
| Inspector | `monitor`, `questions`, `decide`, the offline dashboard and the MCP server (21 tools) |
| Agent kit | 8 agents, 7 skills, 6 workflows, 4 hooks, MCP configuration |
| Feedback | cde-json, ifc-json and vectorpdf-json write their own cards and read the registry back with `--context` |
| Local AI | Opt-in, loopback only, three kinds of proposals, each waiting for your approval |
| Benchmark | `GLD01_EU`, a synthetic project with 10 planted errors |

**Released in 0.2.0**

| Part | Content |
|---|---|
| Mail background | Dated statements from e-mails beside open questions and current decisions, for information only ([details](docs/reference.md#mail-background)) |

**Next**

- Test on real project data, and on Windows and Linux.
- Check the dashboard inside more MCP hosts.
- Open the ICDD export in other ICDD tools.
- Measure local AI proposals with real models.
