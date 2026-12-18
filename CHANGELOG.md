# Changelog

All notable changes to `haparchida-aec-orchestrator` are listed here. Versions follow [Semantic Versioning](https://semver.org/).

## Unreleased

## 0.2.0 (2026-12-18)

E-mails as background for your decisions, and fixes from a full review. The card format is unchanged.

### Changes that can affect you
- `registry.json`: a space in an entity key (a room called "Meeting room") is written as `%20`, and `key_raw` holds the exact key. Before, the converters refused the whole file with `--context`. Question IDs and recorded answers stay valid.
- A `project_profile.json` with errors stops `sync` with a message. Before, the defaults were used without a word.
- Converter runs are off while `agent_settings.json` cannot be read, because the file may forbid them. The dashboard shows the reason.

### Added
- **Mail background** (`aec_orchestrator/monitor/mail_context.py`): `questions`, `monitor`, the dashboard and the MCP tools `get_question`, `list_open_questions` and `list_decisions` show dated statements from e-mails beside a question, and mark a decision when a newer mail says something else. The data comes from haparchida-outlook-markdown 0.11.0 (`raw/mail/mail_context.jsonl`). It is shown only: `sync` never reads it, and it never opens, answers or counts a question.
- Zenodo DOI `10.5281/zenodo.25223991` (all versions) in `CITATION.cff` and as a badge in the README. Version 0.1.0 has the DOI `10.5281/zenodo.25223992`.

### Changed
- haparchida-outlook-markdown is described as what it is since 0.10.0: a converter for exported Outlook archives that you run yourself. The hub still never starts it, because it reads private mail.
- README: the picture of the series analysis page links to its folder.
- The run log keeps a short hash instead of the computer's name, and the command without your home folder.

### Fixed
- **Shared contract kit** (new hash `c78d70ba213d`; the card format `haparchida.card/1` is the same). "Haus 2 OG 3" is storey 3, not 2. Numbers such as `1'234.50`, "+1.234,50 m" and "+3 200 mm" are read, and two numbers next to each other are no longer joined into one. A date may have a time and a time zone. "Nicht freigegeben" and "not issued for construction" are no approval. The privacy check also finds `/media/` paths and e-mail addresses with umlauts. cde-json 0.3.0, ifc-json 0.4.0 and vectorpdf-json 0.3.0 carry the same kit; cards of earlier versions are still read, and a single value that the stricter check refuses no longer costs the whole card.
- Questions: "one revision, two different files" from cde-json no longer disappears after `sync`. The session hooks list the same open questions as the dashboard, not answered ones. A question you answered with "a different document" puts the file on the unmatched list.
- A source that says "unknown" no longer contradicts one that states a value, so it opens no question.
- Decisions: an answer is kept when the last line of the log has no line break; new evidence on the same answer is recorded; an e-mail address in a question's title is no longer written to the log; the MCP confirmation shows the note, the role and the reason code too; the dashboard says "not saved" when an answer is refused.
- Adapters: one e-mail address or local path in a text no longer drops the whole CDE register, only that value. Map coordinates in millimetres or feet are converted to metres. Evidence of levels and elevations points to the right place in the drawing's file.
- Rooms: the object type of an IFC room counts for its role, property sets of the IFC standard no longer turn a room into an MEP space, and an area with a unit that cannot be converted is left out. A drawing that names no building finds the model room when only one building has it. Upper and lower case revisions are one revision.
- Converter runs: output in another encoding no longer leaves a run on "running", and a converter can no longer read the server's own input.
- Privacy check of the hooks: finds Windows paths, folder names with spaces and e-mail domains with umlauts. The command guard also asks before `git push origin main --force` and `rm -r -f`.
- Converter outputs and a `registry.json` with values of the wrong type, for example after an edit by hand, no longer stop the dashboard and the session hooks with a Python error. The dashboard names a converter file that could not be read.
- Settings saved with a byte order mark (Windows editors) are read. An empty `outputs` block, a list as a status and an unwritable `--html` path no longer end in a Python error. The history counts more than 200 answers.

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
