# How haparchida-aec-orchestrator works

This page explains, step by step, how the orchestrator works with the other `haparchida-*` converters. The picture below is the quick overview; the sections after it go into detail.

![Overview of haparchida-aec-orchestrator: project files go through the converters, which write one card per source; the hub's sync reads the cards and writes registry.json, events.jsonl and _status.md; you decide conflicts; converters can read the registry back with --context.](overview.svg)

Vector version: [overview.svg](overview.svg). Raster version: [overview.png](overview.png) (2430 × 1590 pixels).

> Everything on this page is part of 0.2.0, except `haparchida-dms_ecm-json`, an optional future converter. The binding rules are in [`CARD_SPEC.md`](../aec_orchestrator/contract/CARD_SPEC.md#rules-binding).

---

## 1. A project round trip

What you run, and what each tool writes, from the first conversion to the second `sync`.

```mermaid
sequenceDiagram
    autonumber
    actor You
    participant CV as Converters (cde, ifc, vectorpdf)
    participant HUB as haparchida-aec-orchestrator
    participant WS as _orchestrator/
    You->>CV: Convert the project files
    CV-->>CV: Write native outputs and one card per source
    You->>HUB: sync the project folder
    HUB->>WS: Write registry.json, append events.jsonl, regenerate _status.md
    You->>WS: Read the open questions in _status.md
    You->>HUB: decide Q-... with the value you choose
    HUB->>WS: Append a decision event, update the resolved view
    You->>CV: Convert again with --context _orchestrator/registry.json
    CV-->>CV: Add context_fills and cross_checks, keep own observed values
    You->>HUB: sync again
    HUB->>WS: Context echoes are ignored, so no new events
```

- **Steps 1–2:** each converter keeps writing its own native output. The card is a small extra file that lists what the converter observed, with the evidence for each value. When an output has no card (pdf-markdown records, e-mail notes, files from older converter versions), the hub builds one itself (`hub-adapter`); a converter's own card replaces the adapter card for the same source.
- **Steps 3–7:** `sync` never changes a converter's output. It writes its own files to `_orchestrator/`, and only you settle a disagreement.
- **Steps 8–11:** with `--context`, a converter adds what the other sources know, marked `origin: "context"`. The orchestrator ignores these echoes when it counts agreement, so a second `sync` adds no new events.

---

## 2. Inside `sync`

How the orchestrator turns many cards into one registry.

```mermaid
flowchart TD
    A["Find *.card.json files;<br/>hub adapters build cards from<br/>pdf-markdown records, e-mail notes,<br/>validation reports and outputs<br/>without a card"] --> B{"Valid?<br/>schema, privacy,<br/>kit version"}
    B -- no --> B1["Listed in _status.md,<br/>not used"]
    B -- yes --> C["Mark stale cards whose<br/>outputs are missing,<br/>drop duplicates"]
    C --> D["Link files to CDE containers<br/>first unique match wins:<br/>1 same SHA-256<br/>2 container ID + revision<br/>3 container ID<br/>4 same filename<br/>5 filename without revision suffix"]
    D --> D1{"Match?"}
    D1 -- "none" --> UM["Unmatched list"]
    D1 -- "more than one" --> Q
    D1 -- "exactly one" --> E["Group storeys and rooms<br/>storey: level name + elevation rank<br/>room: storey + room number"]
    E --> F{"Compare the claims<br/>for each key<br/>context echoes ignored"}
    F -- "all agree" --> S1["agreed"]
    F -- "only one source" --> S2["single_source<br/>fills a gap if confidence<br/>is medium or higher"]
    F -- "two confident<br/>sources differ" --> S3["conflict"]
    F -- "nothing usable" --> S4["unresolved"]
    S3 --> Q["Open question in _status.md<br/>both values with their sources"]
    Q --> YOU(["You: decide"])
    YOU --> S5["decided"]
    UM -. "optional local AI,<br/>loopback only" .-> P["proposal"]
    S4 -.-> P
    P --> V{"Deterministic<br/>checks pass?"}
    V -- yes --> S6["proposed_verified:<br/>low confidence,<br/>waits for your approval"]
    V -- no --> S7["proposed_pending:<br/>waits for you"]
    S1 & S2 & S5 & S6 --> W["Write registry.json,<br/>append events.jsonl,<br/>regenerate _status.md"]
```

Every key in the registry ends in one of these states:

| State | Meaning |
|---|---|
| `agreed` | All sources give the same value. |
| `single_source` | Only one source has a value. It fills the gap if its confidence is medium or higher, with a record of where it came from. |
| `conflict` | Two sources with confidence medium or higher, from different tools or files, disagree. The orchestrator never chooses; the conflict becomes an open question. |
| `decided` | You chose the value with `decide`. The decision is an event in `events.jsonl`. |
| `unresolved` | No usable value yet, for example a room label that matches no IFC space. |
| `historical` | The CDE and an older revision's sheet disagree on status or suitability. The sheet shows the status printed at issue and a newer revision exists, so no question is asked. When two or more older revisions of one drawing disagree, one `status_history` question asks you to check the issue history (transmittals, delivery list). |
| `proposed_verified` | A local AI proposal for an unresolved or unmatched item passed the deterministic checks (for example, the quoted evidence appears in the source and the elevation is within tolerance). It stays at low confidence and opens a question; `--context` does not use it until you approve it. |
| `proposed_pending` | A local AI proposal that did not pass the checks. It waits for you. |

- **Matching:** after a match by container ID or file name, a file whose SHA-256 differs from the revision the CDE knows opens a `changed_content` question. A name that only nearly matches opens a `possible_match` question; it is never linked by itself.
- **Identical files:** the same file converted twice (same name, same SHA-256) is kept once automatically. Files with different names but the same content are linked each to its own container, and an `identical_files` question asks whether that is right ("keep all") or only one should be used.
- **Status:** a status conflict on the current revision stays a `registry_conflict` question; decide it from a proven source, such as the CDE's issue history or the delivery list.
- **IFC models:** each model has its own folder `ifc_out/<model>/` and its own card, tagged with its discipline (from the ISO 19650 role code in the file name, or else the folder name). Room areas come from the standard quantities (`Qto_SpaceBaseQuantities`, high confidence), then `Pset_SpaceCommon`, other area quantities, or an authoring tool's `Area` property (medium confidence); a room number from `Pset_SpaceCommon.Reference` or a `Number` property when the space name is not a number. Property sets that share a name on one element open an `ifc_duplicate_pset` question: may they be merged, or must they stay apart?
- **Storeys:** the level name and the elevation rank must agree for a high-confidence storey key; if they disagree, a `storey_level` question opens.
- **Your answers:** `decide` writes to `_orchestrator/decisions.jsonl`; the next `sync` applies it. A second `sync` with nothing new writes no new events and leaves `registry.json` unchanged.

The AI step is off by default and accepts only local servers (LM Studio, Ollama or another OpenAI-compatible server on `127.0.0.1`, `::1` or `localhost`). It never resolves a conflict between observed values.

---

## 3. AI assistants and the agent kit

How any AI assistant can drive the whole series through the public agent kit in [`aec_orchestrator/agent_kit/`](../aec_orchestrator/agent_kit/) and [`AGENTS.md`](../AGENTS.md).

```mermaid
flowchart LR
    AI(["Any AI assistant<br/>Claude Code, Codex, Cursor,<br/>Windsurf, Gemini, LM Studio"])
    AI --> ENTRY["AGENTS.md<br/>agent_kit/defaults"]
    ENTRY --> COORD["aec-orchestrator-coordinator<br/>routes each file type"]
    COORD --> SP1["cde-lifecycle-specialist"] --> T1["cde-json"]
    COORD --> SP2["ifc-model-specialist"] --> T2["ifc-json"]
    COORD --> SP3["vectorpdf-drawing-specialist"] --> T3["vectorpdf-json"]
    COORD --> SP4["pdf-document-specialist"] --> T4["pdf-markdown<br/>optional"]
    COORD -- "validate, contract check,<br/>sync, monitor" --> T5["haparchida-aec-orchestrator"]

    subgraph HOOKS["Hooks: allow, deny or ask"]
        direction TB
        H1["1 session start<br/>session_briefing"]
        H2["2 before an action<br/>safety_and_privacy_guard"]
        H3["3 after an action<br/>card_and_contract_check"]
        H4["4 session end<br/>workspace_consistency_check"]
        H1 ~~~ H2 ~~~ H3 ~~~ H4
    end
    HOOKS -. "check the<br/>assistant's actions" .-> AI

    subgraph MCP["MCP bundle"]
        direction TB
        M1["cde-json mcp"]
        M2["vectorpdf-json mcp"]
        M3["pdf-markdown mcp<br/>off by default"]
        M4["inspector mcp<br/>(hub)"]
        M1 ~~~ M2 ~~~ M3 ~~~ M4
    end
    AI -. "query outputs" .-> MCP
```

- **Routing:** the coordinator sends each kind of file to its specialist, and each specialist runs one converter's command line. CDE exports go to `cde-json`, IFC models to `ifc-json`, vector drawings to `vectorpdf-json`, and reports and specifications to the optional `pdf-markdown`. E-mail notes that the user exports with `haparchida-outlook-markdown` are only read, never converted by an agent.
- **Hooks:** the four hooks answer allow, deny or ask. Before an action, the guard blocks non-loopback AI servers, personal paths or e-mail addresses in cards, and hand-edits to generated files or kit copies.
- **MCP:** the bundle lists read-only MCP servers for the converter outputs and the hub's inspector (section 4). `ifc-json` has no MCP server; assistants read its JSON and Markdown files directly. `haparchida-pdf-markdown` (AGPL-3.0-only) is used only as a separate program and is off by default.

`haparchida-aec-orchestrator agent init --to <project>` copies the defaults into a project, and `agent mcp-config --project <project>` writes the MCP configuration.

---

## 4. The inspector: status, open questions, your decisions

The inspector reads what the converters already wrote, turns the points they could not settle into **open questions** for you, and keeps your answers in an append-only log. It works before any `sync`. Once `registry.json` exists, the questions come from the registry (conflicts, ambiguous or possible matches, changed content, storey levels) instead of the CDE discrepancy flags, and the MCP server adds read-only registry tools: `get_entity`, `find_entities`, `trace_artifact`, `get_claims`, `query_issues`, `query_validations`, `get_decision_graph` and `search_claims`.

```mermaid
flowchart LR
    subgraph OUT["Converter outputs in the project"]
        direction TB
        O1["cde_out/*.cde.json<br/>discrepancies, events"]
        O2["ifc_out/*.roundtrip_audit.json"]
        O3["vectorpdf_out/*.json<br/>title blocks, audit"]
        O4["pdf_markdown_out/_library<br/>page checks"]
        O5["raw/mail/*.md<br/>e-mail notes"]
    end
    OUT --> COL["monitor<br/>read-only collectors"]
    COL --> Q["open questions<br/>Q-xxxxxxxx"]
    DEC[("_orchestrator/<br/>decisions.jsonl")] --> Q
    Q --> VIEW["status, questions,<br/>charts, history"]
    VIEW --> CLI["CLI: monitor,<br/>questions"]
    VIEW --> HTML["monitor --html<br/>offline dashboard"]
    VIEW --> MCPS["mcp --project<br/>resources, tools, prompts,<br/>dashboard App"]
    YOU(["You"]) -- "decide, or confirm<br/>in your MCP host" --> DEC
    MCPS -. "run_converter,<br/>after you confirm" .-> RUNS[("_orchestrator/<br/>runs.jsonl")]
```

- **Open questions** are the points a converter flagged and cannot settle alone: a CDE status that differs from the title block, a file name and title block with different revisions, an IFC round-trip difference, PDF pages that were not converted or have low text coverage, an e-mail note linked to no container. Each question shows the values side by side with their sources, the possible answers (each value, the question's own options, your own value, or dismiss) and how long it has waited. Its ID stays the same while the values stay the same.
- **Your decisions** go to `_orchestrator/decisions.jsonl`, one line each, never rewritten. A later answer to the same question supersedes the earlier one. When the source changes (the drawing is converted again with another revision), the question is replaced by a new one and the old decision shows as `superseded`.
- **The dashboard** is one HTML page with the series board, "Waiting for you", charts and the decision log. As a file (`monitor --html`) it is read-only and shows the `decide` command for each answer. Inside an MCP host that supports MCP Apps, `show_dashboard` shows the same page, and your Confirm click records the answer.
- **The MCP server** (`haparchida-aec-orchestrator mcp --project <dir>`, MCP spec 2026-07-28) gives assistants the outputs as resources, read-only tools, and one prompt per skill. `record_decision` and `run_converter` act only after you confirm. A converter run uses the command in your project settings, returns a handle `R-…`, and is logged in `_orchestrator/runs.jsonl`; outlook-markdown is never run. A run whose server stopped (or that ran longer than the time limit plus 5 minutes) is marked `aborted`, and the dashboard, `monitor`, the session-start hook and `list_runs` show it, so you know to run it again.

---

## 5. The haparchida series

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
