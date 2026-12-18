# haparchida-aec-orchestrator: reference

Details that the [README](../README.md) leaves out. Step-by-step diagrams are in [how-it-works.md](how-it-works.md). A recorded test run on an open building dataset is in [test-results.md](test-results.md).

## Contents
- [Why an orchestrator](#why-an-orchestrator)
- [How the parts fit together](#how-the-parts-fit-together)
- [The agent kit](#the-agent-kit)
- [The inspector](#the-inspector)
- [The card contract](#the-card-contract-haparchidacard1)
- [European project profile & georeferencing](#european-project-profile--georeferencing)
- [Output files](#output-files)

---

## Why an orchestrator

Each converter sees one side of a project:
- The CDE register knows a drawing's status and revision.
- The drawing's title block shows what is printed on the sheet.
- The IFC model knows the storeys, their elevations and the rooms.

The three often disagree, or one knows what another is missing. The orchestrator collects what every converter observed, fills the gaps of one source from another with a record of where each value came from, and lists every disagreement for a person to decide. Nothing is overwritten silently.

---

## How the parts fit together

The converters never call each other. They exchange plain files: the hub's contract kit tells them how to write a card, the hub reads all cards into one registry, and the converters can read that registry back. The dashed line to `haparchida-dms_ecm-json` marks an optional future converter.

```mermaid
flowchart LR
    KIT["Contract kit<br/>haparchida.card/1<br/>(canonical copy in the hub)"]

    subgraph CONV["Converters: separate repositories, no shared code"]
        direction TB
        C1["haparchida-cde-json<br/>CDE registers, ISO 19650 folders,<br/>BCF, openCDE, ICDD"]
        C2["haparchida-ifc-json<br/>IFC models"]
        C3["haparchida-vectorpdf-json<br/>vector PDF drawings"]
    end
    C4["haparchida-pdf-markdown<br/>reports, specifications, standards<br/>optional, AGPL, run separately"]
    C5["haparchida-outlook-markdown<br/>e-mails as Markdown notes<br/>optional, run by the user"]
    C6["haparchida-dms_ecm-json<br/>DMS/ECM exports<br/>optional, future"]

    CARDS["Native outputs<br/>+ one card per source<br/>*.card.json"]
    PMD["pdf-markdown records<br/>and e-mail notes"]

    SYNC["haparchida-aec-orchestrator<br/>sync"]

    subgraph ORCH["_orchestrator/ in the project folder"]
        direction TB
        REG["registry.json<br/>one entry per container,<br/>storey and room"]
        EVT["events.jsonl<br/>append-only log"]
        STA["_status.md<br/>open questions"]
    end

    YOU(["You"])

    KIT -. "copied byte for byte,<br/>hash-pinned" .-> CONV
    CONV -- "1 write" --> CARDS
    C4 --> PMD
    C5 --> PMD
    C6 -. "future" .-> SYNC
    CARDS -- "2 read" --> SYNC
    PMD -- "adapter" --> SYNC
    SYNC --> ORCH
    STA -- "conflicts" --> YOU
    YOU -- "decide" --> SYNC
    REG -- "3 --context" --> CONV
```

1. Each converter writes a **card** (`<name>.card.json`) next to its normal output. A card lists observations ("claims") about containers, revisions, storeys and rooms. Each claim keeps the original text, a normalized English value, the rule that produced it, a pointer to the evidence and a confidence. For pdf-markdown records, e-mail notes, validation reports and outputs without a card, the hub's **adapters** build the card from the native output; these cards are marked `hub-adapter`.
2. `haparchida-aec-orchestrator sync <project folder>` reads all cards and writes a registry, an event log and a status file to `<project folder>/_orchestrator/` (see [Output files](#output-files)). A second run on unchanged inputs changes nothing.
3. Converters can read the registry back (`--context`) and add what the other sources know to their own output, again with provenance.

Optional local AI (`sync --llm lmstudio|ollama|openai`, off by default) only proposes, for example which IFC storey "1. Obergeschoss" or "OKFF +3.20" means. A proposal stays at low confidence, whether or not it passes the deterministic checks, until you approve it.

---

## The agent kit

The repository also ships a public, vendor-neutral agent kit ([`aec_orchestrator/agent_kit/`](../aec_orchestrator/agent_kit/) and root [`AGENTS.md`](../AGENTS.md)) to control the entire `haparchida-*` series from any AI assistant or agent runtime (Claude Code, Codex, Cursor, Windsurf, LM Studio, Gemini/Antigravity, or custom Python loops) with zero personal paths and zero vendor lock-in:

- **Default settings (`defaults/agent_settings.json`):** Routing rules, English default, provenance/privacy governance, loopback-only local AI defaults (`off`, `temperature=0`, proposals-only), and read-only MCP posture.
- **8 agents (`agents/`):** `aec-orchestrator-coordinator`; one specialist per converter (`cde-lifecycle-specialist`, `ifc-model-specialist`, `vectorpdf-drawing-specialist`, `pdf-document-specialist`); and three for project roles (`information-manager-ilc`, `compliance-and-permit-auditor`, `handover-aim-dbl-specialist`).
- **7 Open Agent Skills (`skills/*/SKILL.md`):** Intake routing, per-converter conversion skills, card reconciliation, and monitoring with the inspector.
- **6 workflows (`workflows/`):** Workspace bootstrap, full project ingestion, conflict resolution, loopback local AI adjudication, contract kit maintenance, and monitor-and-decide.
- **4 stdlib lifecycle hooks (`hooks/`):** `session_briefing`, `safety_and_privacy_guard`, `card_and_contract_check`, and `workspace_consistency_check` (CLI flags or neutral JSON stdin/stdout; a stdin payload must arrive within `HAPARCHIDA_HOOK_STDIN_WAIT` seconds, default 0.5).
- **Neutral MCP bundle (`mcp/`):** Standard stdio `mcpServers` config for read-only `cde-json` and `vectorpdf-json`, the hub inspector, and an explicit opt-in for the external `AGPL-3.0-only` `pdf-markdown`.

---

## The inspector

The inspector shows where every converter and the hub stand, and lists the **open questions**: the points the converters cannot settle alone, so you decide. Examples: the CDE register says "Published" but the title block says "Shared"; a file name and its title block give different revisions; an IFC round-trip difference; PDF pages that were not converted; an e-mail note linked to no container. It works on the converters' outputs, before any `sync`; once `registry.json` exists, the questions that compare sources come from the registry.

Each question shows what is unclear, the values side by side with their sources, the possible answers (each value, your own value, or dismiss) and how long it has waited. Your answers go to an append-only decision log, `_orchestrator/decisions.jsonl`; a later answer supersedes an earlier one, and when the source changes the question is replaced by a new one.

```text
Waiting for you: 4            oldest wait 329 days

! Q-d1b31343  vectorpdf-json · revision mismatch
  PRJ01-ARC-B1-01-GR-0101: file name and title block give different revisions
  File name    C   (file name)
  Title block  B   (title block)
  [File name: C] [Title block: B] [Enter your own value] [Dismiss]
```

You can use it three ways:

- **Command line:** `monitor`, `questions`, `decide` (below). `monitor --html <file>` writes the dashboard as one offline HTML file: series board, "Waiting for you", charts (ISO 19650 status, CDE events per week, drawing revisions per plan, IFC round-trip results, PDF page types and coverage, questions over time), decision log and runs. The file is read-only and shows the `decide` command for each answer.
- **MCP server (`haparchida-aec-orchestrator mcp --project <dir>`, MCP 2026-07-28):** the converters' outputs as resources, read-only tools, one prompt per skill, and the same dashboard as an MCP App inside hosts that support it. Answers and converter runs are written only after you confirm: the host asks you (`input_required`), or you click Confirm in the dashboard. A host that can do neither gets the command to run yourself. Runs use only the commands in the project settings; outlook-markdown is never run, pdf-markdown only when enabled.
- **Session hook:** `agent hook session-start --project <dir>` reports how many questions wait for you.

### Mail background

A decision can grow old: you confirm "shared", and two weeks later the client approves the drawing by e-mail. The hub compares values, not dates, so a sync alone does not show this. haparchida-outlook-markdown can write `raw/mail/mail_context.jsonl`, dated statements about drawings found in the project's e-mails. The inspector shows them in two places:

| Where | What | When |
|---|---|---|
| a question, open or answered | `mail_background`: up to five dated statements about the same drawing and the same key (revision, status or suitability), newest first | always, if there are any |
| a current decision | `newer_mail`: the mail, its value, and a ready `decide` command | the last mail about this drawing and key states another value, and you could not have known it when you decided: it was sent later, it applies from a later day, or its archive was imported later (this last case needs the revision's upload date in the register) |

```text
Decisions with newer mails: 1 (your answers stay valid until you change them)
Q-b0236d31  container:PRJ01-ARC-B1-01-GR-0101 · status = shared, decided 2026-02-10
    2026-03-12  mail a5acab11  client -> architect  status = published  [revision C; AI reading, check the mail]
    to keep your answer: haparchida-aec-orchestrator decide --project . Q-b0236d31 --value shared --evidence-ref mail:a5acab11 --note 'checked mail a5acab11'
```

**It is information, not evidence that decides.** `sync` never reads this file: the registry, the events, the questions and their number are the same with and without it. A statement is shown only beside a question or a decision that is there already. Open the mail (the eight characters are at the end of its note's file name), then answer again with `decide`, with the same or another value. The same value needs a `--note` to count as a new answer; the printed command has one. The note then goes away.

There is no `newer_mail` for a statement with the same value ("Published A1" and "published" are the same), about an older revision or one whose order is not certain, from a sender without the right to approve, older than the register's own entry, or with a start date still to come (shown as announced). A mail about a newer revision than the register's does give one.

The file holds one JSON object per line, schema `outlook_markdown.context/1`. The first line is a summary (`kind: "summary"`, `mails`, `statements`, `last_mail`), every other line one statement:

| Field | Meaning |
|---|---|
| `schema`, `kind` | `outlook_markdown.context/1`, `statement` |
| `id`, `mail_id` | statement ID; the eight characters that lead back to the mail's note |
| `sent`, `imported` | when the mail was sent (UTC, or empty), and when its archive was first read |
| `applies_from` | day from which the statement applies, if the mail names one |
| `from_role`, `to_roles` | roles from the list below, never names or addresses; anything else is shown as `other` |
| `container`, `revision` | the drawing, and the revision if one is named |
| `key`, `value` | `revision`, `status` or `suitability`, and what the mail says |
| `approver` | for approvals: `true` or `false` if the sender may or may not approve, `null` if not known |
| `read_by` | `rule` (a clear sentence) or `ai` (a local model's reading; check the mail) |

Roles: `client`, `client representative`, `project manager`, `architect`, `landscape architect`, `interior architect`, `structural engineer`, `mep engineer`, `electrical engineer`, `fire engineer`, `civil engineer`, `building physics`, `surveyor`, `checking engineer`, `authority`, `consultant`, `bim manager`, `document control`, `site manager`, `contractor`, `subcontractor`, `supplier`, `facility manager`, `user`, `appointing party`, `lead appointed party`, `appointed party`, `other`.

A status is `wip`, `shared`, `published` or `archived`. Lines with other fields, values or shapes are skipped and counted, so no mail text can get in. A file that is damaged or over 16 MB is ignored, and `monitor` says so; from a file with lines of a newer format, only the known lines are used.

---

## The card contract (`haparchida.card/1`)

The contract kit in [`aec_orchestrator/contract/`](../aec_orchestrator/contract/) is copied byte for byte into every converter. The repositories share files, never code imports.

| File | Content |
|---|---|
| [`CARD_SPEC.md`](../aec_orchestrator/contract/CARD_SPEC.md) | The specification and the binding rules |
| `card_v1.schema.json`, `context_v1.schema.json` | JSON Schemas (2020-12) |
| `vocab_v1.json` | English canonical values with EN/DE/NL/FR/IT/ES/Nordic/PL aliases: status, discipline, document and drawing type, level codes, European area standards, vertical datums, contractual roles, 7 role-code packs (`uk_na_2018` follows the UK National Annex; the others are based on national standards and practice), and the claim-key registry (`geo.*`, `provenance.*`, `facility.*`, `space.role`, `issue.*`, `validation.*`) |
| `card_check.py` | Validation and shared parsers (multilingual levels, US/European floor conventions, European vertical datums, custom ISO 19650 container-ID regexes, salted `pseudonymize_actor()`), standard library only |
| `KIT.sha256` | Pins the kit; each converter checks its copy against this hash |

---

## European project profile & georeferencing

An optional `<project folder>/_orchestrator/project_profile.json` (`haparchida.project_profile/1`, loaded by `aec_orchestrator/project_profile.py`) configures regional and contractual conventions without editing code:

| Key | Default | Purpose |
|---|---|---|
| `national_annex` | `"generic"` | National role-code pack: `generic`, `uk_na_2018`, `de_din_spec_91391`, `at_oenorm_a6241`, `ch_sia_2051`, `fr_xp_p07_150`, `nl_ils` |
| `phase_template` | `"iso19650_gates"` | Not used yet: stored for later. Neutral ISO 19650 default or national/EU preset (`hoai_lp1_lp9`, `riba_2020`, `sia_112`, `lm_vm_2023`, `eu_dbl_lifecycle`, `dbl_handover`) |
| `storey_numbering_convention` | `"european"` | `"european"` (`00` ground, `01` first floor) or `"us"` (`1st floor` → `00`) |
| `ground_level_code` | `"00"` | Not used yet: stored for later. Project ground-level code (`"00"` or `"01"`) |
| `area_standard` | `"iso_9836"` | Not used yet: stored for later. Measurement standard (`iso_9836`, `din_277`, `ipms_1`–`3`, `rics_gia`/`nia`/`gea`, `nen_2580`, `sia_416`, `fr_sdp`/`su`) |
| `vertical_datum` | `"evrf2019"` | Not used yet: stored for later. Reference datum (`evrf2019`, `dhhn2016`, `dhhn92`, `nap`, `ngf_ign69`, `odn`, `ln02_ch`, `adria_at`, `local`) |
| `container_id_regex` | `null` | Optional regex with named groups for 6-, 7-, or 8-field / legacy container IDs |
| `role_overrides` | `{}` | Project-specific role-code overrides (`{"X": "discipline"}`) |
| `provenance_salt` | `null` | Your own secret project salt for `provenance.actor_hash` (`role:<contractual_role>#<12hex>`). Without one, cards keep the contractual role and carry no hash |

- **Errors in this file:** text that is not valid JSON, or a `container_id_regex` that is not a valid pattern, stops `sync` with a message. It is not replaced by the defaults.
- **Multi-building & IFC 4.3 facilities:** Storeys and spaces are ranked and keyed per building when a model defines multiple buildings (`storey:<building>/<code>`, `space:<building>/<level>/<number>`), and IFC 4.3 infrastructure facilities (`IfcBridge`, `IfcRoad`, `IfcRailway`, `IfcMarineFacility`) emit `facility.id` and `facility.ifc_class`. A room on a drawing that names no building joins the model room when exactly one building has that number on that level. When several buildings have it, the drawing room stays a separate entry and no question is opened: check such rooms yourself.
- **Architectural rooms vs. MEP spaces & cross-storey matching:** IFC spaces carry `space.role` (`architectural_room` vs. `mep_space`), isolating MEP spaces (`@mep`) from architectural rooms so Revit rooms and MEP spaces do not produce false area conflicts. When a drawing room number matches an IFC space on a different storey, `sync` opens a `cross_storey_room_match` question (`same_room` merges and reconciles the room; `different_rooms` keeps them apart).
- **Federated georeferencing check:** `adapters/ifc.py` extracts `IfcProjectedCRS`, `IfcMapConversion` (`LoGeoRef50`), and `IfcSite` (`LoGeoRef20`) into `geo.*` claims; `sync` raises a `georeferencing_mismatch` question when federated IFC models disagree on CRS, vertical datum, or coordinates by more than `0.05 m`.
- **Two-tier legal provenance:** Cards never store raw personal names, e-mails, or home paths, while preserving organizational and contractual accountability (`provenance.originator_org`, `provenance.contractual_role`, `provenance.actor_hash`). `decisions.jsonl` supports optional privacy-checked `actor_role`, `rationale_code`, and `evidence_refs`.

---

## Output files

### Written by the inspector

The inspector writes only these files to `<project folder>/_orchestrator/`, and only when you run `monitor` or `decide`, or confirm an answer or a run:

| File | Content |
|---|---|
| `decisions.jsonl` | Your answers (`haparchida.decision/1`), append-only, with optional `actor_role`, `rationale_code` and `evidence_refs` |
| `monitor_history.jsonl` | One point per `monitor` run or decision, only when something changed |
| `runs.jsonl`, `runs/R-….log` | Converter runs you confirmed (`haparchida.run/1`) and the end of their output; a run whose server stopped is marked `aborted` |

### Written by `sync`

`sync` writes these files to `<project folder>/_orchestrator/`:

| File | Content |
|---|---|
| `registry.json` | `haparchida.registry/1`: the cards used, one entity per container, revision, storey and room (with optional site/building/facility scope) with every claim (and its provenance) and a resolved value per key (`agreed`, `single_source`, `conflict`, `decided`, `unresolved`, `historical`), the links from files to containers with their tier, the open questions (including `cross_storey_room_match` and `georeferencing_mismatch`), unmatched items and counts; validated against `context_v1.schema.json`. A space in an entity key is written as `%20` (the schema allows no spaces), and `key_raw` holds the exact key |
| `events.jsonl` | `haparchida.event/1`: an append-only log of cards, links, questions and applied decisions; event IDs hash what happened, so a rerun appends nothing |
| `_status.md` | Open questions with both values, their sources and the `decide` command; stale or invalid cards; unmatched files, containers and rooms; your decisions; coverage |

Links follow fixed tiers: T1 same sha256 as a CDE revision, T2 container ID and revision, T3 container ID, T4 file name, T5 file name without the revision suffix; T6 (similar ISO 19650 name) only asks. Storeys get a level code from their name and from their elevation order; when the two disagree, you decide. Rooms of an older drawing revision are left out of the room comparison.
