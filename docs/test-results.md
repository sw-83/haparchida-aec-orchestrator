# haparchida-aec-orchestrator: test results on an open building dataset

This page records one test run of `haparchida-aec-orchestrator` on a project folder built from an openly licensed building dataset, with the outputs of all `haparchida-*` converters. It lists what was run, what came out, and what the run does not show. The data and the outputs are not part of this repository.

- **Date:** 2026-12-15, with the release code of all converters (earlier runs on 2026-12-11 to 2026-12-13)
- **Repeated:** 2026-12-16 with version 0.2.0 and `haparchida-outlook-markdown` 0.11.0. Every command ended with the expected exit code, and the first `sync` asked the same questions. The tables below are from the run with 0.1.0, except "Results: mail background".
- **Repeated again:** 2026-12-16 with the release code of 0.2.0, the new contract kit (`c78d70ba213d`) and the converters cde-json 0.3.0, ifc-json 0.4.0, vectorpdf-json 0.3.0 and pdf-markdown 0.9.2. Every command ended with the expected exit code; entities, values, links and the 98 open questions of the first `sync` are the same as with the earlier versions. On 2026-12-16, 49 cards that earlier converter versions wrote for this and two other open buildings were checked with the new kit: all are valid. `sync` on this project gives the same entities, links and 98 open questions as with the old kit.
- **Version (tables):** `haparchida-aec-orchestrator` 0.1.0; converters `haparchida-cde-json` 0.2.0, `haparchida-ifc-json` 0.3.0, `haparchida-vectorpdf-json` 0.2.0 and `haparchida-pdf-markdown` 0.9.1
- **Environment:** macOS 27.2, Python 3.13.11; `mcp` 2.3.0 for the inspector MCP server; LM Studio with the model `openai/gpt-oss-20b` for the local AI step. Times are wall-clock times on one laptop.

## Dataset

The **Duplex Apartment**: BSI (2020) "Duplex Apartment Test Files," buildingSMART International, CC BY 4.0, <https://github.com/buildingsmart-community/Community-Sample-Test-Files>. The project folder `raw/` held:

- the five IFC models of the dataset (architecture, MEP, rooms and spaces, electrical, plumbing), each converted into its own folder `ifc_out/<model>/`, and the 47 product documents, unchanged;
- inputs **derived** from it for this test (changed works of the CC BY source): a register CSV with ISO 19650 IDs (56 rows: 48 COBie documents, 5 models, 3 drawing revisions), three vector plan sheets drawn from the model (Level 1 at P01 and P02, Level 2 at P01), and five e-mail notes in the outlook-markdown format;
- an answer file written before the run, with two planted disagreements and the expected links:
  1. drawing `…-0102`: Published A1 in the register, Shared S2 on the sheet (status and suitability);
  2. room A102: 30.14 m² in the model, 32.50 m² on sheet P02;
  3. expected links: both drawings to vectorpdf-json and outlook-markdown, the model containers to ifc-json.

## How to repeat it

Every command in the six workflows of the agent kit (`aec_orchestrator/agent_kit/workflows/`) was run on the project folder as written there, followed by:

```bash
haparchida-aec-orchestrator sync <project> --llm off --json          # first run and a repeat run
haparchida-aec-orchestrator sync <project> --llm lmstudio            # local AI proposals, opt-in
haparchida-aec-orchestrator sync <project> --fail-on-conflicts       # exit 3 with conflicts
haparchida-aec-orchestrator questions --project <project> --json
haparchida-aec-orchestrator decide --project <project> <question-id> --value <answer>   # also --dismiss
haparchida-aec-orchestrator monitor --project <project> --json --no-record
haparchida-aec-orchestrator agent hook <session-start|pre-action|post-action|session-stop> ...
haparchida-aec-orchestrator mcp --project <project>
```

## Results: commands

65 runs, all with the expected exit code. Workflow 02 (ingestion, with the four further models) took about 520 s, of which 482 s were pdf-markdown on 47 documents and 40 s ifc-json on the five models. The local AI step took 224 s; every other command took under 1 s. Workflow steps written with a placeholder path (`decide --project /path/to/project …`) or for the repository's own tests were run as the separate steps listed here.

| Area | Runs | Result |
| :--- | ---: | :--- |
| workflow 01 (bootstrap): `agent init`, `agent status`, `agent validate`, `contract verify`, session-start hook, `agent mcp-config` | 6 | all exit 0 |
| workflow 02 (ingestion): the four converters, ifc-json on the four further models, `validate`, post-action hook; `validate` on each converter's output folder | 14 | converters exit 0; the cards of cde-json, ifc-json and vectorpdf-json are valid. `validate` on the pdf-markdown folder exits 1 with "no card files found": pdf-markdown writes no cards, the hub reads its records through an adapter |
| workflow 03 (reconcile), `sync` (`--json`, a repeat run, `--generated-at`, `--fail-on-conflicts`), `questions` | 9 | the repeat `sync` appends 0 events; `--fail-on-conflicts` exits 3 |
| workflow 06 (monitor and decide), `decide` (a value and `--dismiss`), `sync` after the decisions, `questions --all`, `monitor --json --no-record` | 10 | decisions recorded; an unknown question ID exits 2 |
| hooks: `--self-test` of all four, `--text` output, pre-action checks | 11 | every self-test passes; a remote LLM URL is denied (`HAP-LLM-LOOPBACK`, exit 2); content with an e-mail address and no target path is allowed. In a separate check, the same content written to a card file was denied (`HAP-PRIVACY-CARD`, exit 2) |
| `agent status --json`, `agent validate`, `agent mcp-config` with all options, `agent init --force`, `--version` | 5 | all exit 0 |
| workflow 05 (contract kit) on copies of the three converter repositories, `contract hash`, `contract check` on the original repositories | 8 | all exit 0; the kits in the three converter repositories are identical to the canonical kit (`1f48ec556406`) |
| workflow 04 (local AI) | 2 | the loopback check allows `127.0.0.1`; `sync --llm lmstudio` exits 0 (see "Results: local AI" below) |

## Results: the registry

| Measure | Result |
| :--- | :--- |
| cards | 60 in use: 9 written by the converters (1 cde-json, 5 ifc-json, 3 vectorpdf-json) and 51 from the hub adapters; 9 adapter cards were replaced by the converter cards, and 1 is a `twin` |
| entities | 55 containers, 56 revisions, 5 storeys, 85 spaces |
| keys | 201 agreed, 1,552 single source, 21 in conflict, 1 historical, 41 unresolved |
| links by tier | T1 (same SHA-256) 13, T3 (container ID) 2, T4 (file name) 38 |

Compared with the expected answers:

| Check | Result |
| :--- | :--- |
| expected tool links of the drawing and model containers | all found, no extra link; each of the five models is linked to its own model container |
| product documents linked to their register container | 41 of 41 files that the register lists and that exist under that name |
| files the register lists twice | 3 of 3 became `ambiguous_match` questions |
| byte-identical files under two containers | both linked, one under its own name with `twin_of`; one `identical_files` question asks whether to keep both links or use one file |
| planted status and suitability disagreement on `…-0102` | found (2 `registry_conflict` questions) |
| archived revision P01 of `…-0101` (Archived in the register, Shared S2 printed on the sheet) | state `historical`, no question |
| room areas from the models | read from `GSA BIM Area` (the models have no `Qto_*`); room A102 has 30.14 m² from two models |
| planted area disagreement on A102 (model 30.14 m², sheet 32.50 m²) | found, as a `cross_storey_room_match` question that shows both areas. The model calls storey "Level 1" `00` and the sheet calls it `01`, so the hub keeps the two rooms apart and asks, for all 20 rooms on the sheets |
| other conflicts | 19 room areas: the models give different areas for the same room or MEP space (for example MEP space A102: 27.66 and 30.14 m²) |
| other questions | 1 `ifc_duplicate_pset`: in the plumbing model, 249 elements carry the property set `Mechanical` twice, and 225 of them have different values; the level code of the storey "Roof" |

Open questions after two decisions on the command line and one through the MCP server (`questions --json`):

| Kind | Open | What it asks |
| :--- | ---: | :--- |
| `registry_conflict` | 21 | the two planted values on `…-0102` and the 19 room areas above |
| `cross_storey_room_match` | 20 | whether a room on a sheet and a room in the model with another level code are the same room |
| `ambiguous_match` | 3 | which container a file listed twice in the register belongs to |
| `pdf_pages_not_converted` | 3 | whether to accept pages that pdf-markdown left out (vector drawings, low-resolution scans) |
| `pdf_low_coverage` | 3 | whether to accept pages with little extracted text |
| `mail_unlinked` | 2 | the container of a note that names no container ID: a meeting-minutes example note, and the note that attaches the BCF file |
| `ifc_duplicate_pset` | 1 | whether property sets of the same name on one element may be merged |
| `storey_level` | 1 | the level code of the storey "Roof" in the second group of models |
| `identical_files` | 1 | the two byte-identical window documents |

## Results: local AI

`sync --llm lmstudio` asked the local model 68 questions on this project. Each answer is checked by the hub; an answer that passes stays at confidence `low` and waits as a `pending_proposal` question until the user approves it.

| Task | Asked | Passed the checks | Not proposed |
| :--- | ---: | ---: | :--- |
| discipline of a container without one, from its title | 48 | 44 | 4: no candidate chosen |
| model room that matches a room on a sheet | 20 | 8 | 12: no candidate chosen (11) or no readable answer (1) |

- The 8 room matches are right: same room number, same area. For the other 12 rooms the model gave no match, although one exists.
- **The checks do not judge the meaning.** They test that the answer is a listed candidate, that the quote is in the text and that the numbers are real. The model gave "King Bed" the discipline `interior` and "Queen Bed" `general`; both passed. This is why every proposal needs the user.
- A repeat run took its answers from the cache, asked again only where no readable answer had come, and appended 0 events.
- Another model, or the same model on another day, can answer differently.

## Results: mail background (0.2.0)

The mail background shows dated statements from haparchida-outlook-markdown 0.11.0 beside questions and decisions. All mails were invented.

| Check | Result |
| :--- | :--- |
| the Duplex project with and without `raw/mail/mail_context.jsonl` | `registry.json`, `events.jsonl`, `_status.md`, `decision_graph.json` and all 102 questions (open and answered) byte-identical; one question showed the mails about its drawing |
| the same project with version 0.1.0 and 0.2.0 | same registry and questions, apart from the version number |
| a second, invented project: a question is answered, then a newer mail names another value | one hint beside the decision, no new question; the hint is gone after the question is answered again |
| a mail that was there when the question was answered | no hint |
| this tool in 0.1.0 and 0.2.0 with outlook-markdown 0.10.0 and 0.11.0 | all four combinations work; 0.1.0 ignores the file |
| 30,000 statements in one file | read in 0.42 s |

How many hints are useful on a real project is not known yet. A statement marked "AI reading" can be wrong.

## Results: MCP server

`haparchida-aec-orchestrator mcp --project <project>` was started over stdio and each of its 21 tools was called at least once; none returned an error.

- **Read tools:** `get_status`, `show_dashboard`, `list_open_questions`, `get_question`, `list_outputs`, `read_output`, `get_history`, `list_decisions`, `find_entities`, `get_entity`, `get_claims`, `trace_artifact`, `query_issues`, `query_validations`, `get_decision_graph`, `search_claims`, `list_runs`, `get_run`. `query_issues` and `query_validations` returned empty lists, because this project folder has no BCF, IDS or SHACL input.
- **Confirmed actions:** `record_decision` and `run_converter` refused to act when the client could not ask the user to confirm. With a test client that accepted the confirmation, `record_decision` recorded the decision, and `run_converter` ran cde-json in the project and `get_run` reported it as finished with exit code 0. In a session of the run on 2026-12-12, not repeated since, the client closed right after `run_converter`: the server stopped the converter (exit code −15) and logged the run as `aborted`; `monitor`, the session-start hook and the dashboard (hub tile, in red) showed "1 converter run(s) aborted".
- **`dashboard_record_decision`:** answered that it is for the dashboard only.

## Defects found and fixed

| Symptom | Fix | Test |
| :--- | :--- | :--- |
| `sync`, `questions`, `monitor` and the session-start hook stopped with a `TypeError` once a pdf-markdown document had a page that was not converted | the monitor reads `document.not_converted_pages` as `{page, reason}` objects (the shape pdf-markdown's record documents) as well as plain numbers | `PdfPageListTest`; the test fixture uses the real shape |
| the monitor asked "Which container does this e-mail note belong to?" for notes that `sync` had already linked | links in the registry count once the registry exists | `MailLinkedBySyncTest` |
| a model folder named after its file (`ifc_out/Duplex_Electrical_…/`) gave the discipline claim the method `folder` instead of the file name (2026-12-13) | the source is kept with each candidate name | `SeveralModelsTests` |
| the local AI could match almost no room: it was offered the first 15 model rooms, all on one level (2026-12-15) | the candidates are the rooms with the same number, then those with the nearest area, on any level | `RoomMatchCandidatesTest` |
| the monitor showed "linked 0, unlinked 5" for e-mail notes although `sync` had linked 3 of them (2026-12-15) | the count includes the links in the registry | `MailLinkedBySyncTest` |

## Limits

- One building and derived inputs written for this test. Real projects have other naming errors, other CDE exports and drawings from CAD tools.
- pdf-markdown and outlook-markdown write no cards; their outputs are read through hub adapters.
- A converter run started through `run_converter` lives in the MCP server process; it was tested once kept open until it finished and once with the server stopped early (logged as `aborted`).
- Local AI was tested with one model in LM Studio. The disciplines it proposed were not scored.
- One run on one machine (macOS). Windows and Linux were not tested in this run.
