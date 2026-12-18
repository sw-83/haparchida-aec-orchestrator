# Supported Standards and Test Coverage

This document describes how **`haparchida-aec-orchestrator`** relates to European, international, and national AEC digitalisation standards, what has been verified through automated tests and open building benchmarks, and what has **not** yet been tested.

"Supported" means that the tool reads, writes or checks data of this kind. It is not a claim of conformance, certification or legal compliance.

## 1. European & International Standards Supported

| Standard / Regulation | Scope in `haparchida-aec-orchestrator` | Status |
| :--- | :--- | :--- |
| **ISO 19650-1 / -2** (Information Management & CDE) | 7-field container ID parsing (`parse_iso19650`), custom project regex support (`project_profile.json`), suitability/status vocabularies (`WIP`/`S0`–`S7`/`A1`–`A9`/`B1`–`B9`/`CR`/`Published`/`Archived`), contractual role provenance (`appointing_party`, `lead_appointed_party`, `task_team`). | Supported |
| **ISO 19650-4** (Information Exchange & Acceptance) | Surfaces CDE delivery discrepancies, `changed_content` SHA-256 drift, duplicate twin files (`identical_files`), and validation failures as explicit human-decision questions. | Supported |
| **ISO 16739** (IFC2x3 / IFC4 / IFC4.3) | Reconciles storeys, spaces (`architectural_room` vs `mep_space`), `IfcProjectedCRS` / `IfcMapConversion` georeferencing (`LoGeoRef20`/`50`), and IFC 4.3 infrastructure facilities (`IfcBridge`, `IfcRoad`, `IfcRailway`, `IfcMarineFacility`) across federated models. | Supported |
| **ISO 21597-1 / -2** (ICDD) | Exports `_orchestrator/registry.json` to deterministic `.icdd` ZIP containers (`index.rdf` + `Payload triples/links.rdf`) with `ls:DirectedBinaryLink` entries for containers, spaces, BCF issues, and validations (`export --format icdd`). | Supported |
| **W3C BOT & JSON-LD** | Exports unified `bot:Site` → `bot:Building` → `bot:Storey` → `bot:Space` + ICDD document/issue/validation links (`export --format jsonld`). | Supported |
| **buildingSMART IDS 1.0 & ISO 7817 (LOIN) & W3C SHACL** | Ingests deterministic validation reports (`validation_out/`, `raw/validation/`) into first-class `validation_check` entities; failed checks surface as blocking `validation_failure` questions. | Supported |
| **buildingSMART BCF 2.1 / 3.0** | Tracks first-class `issue` entities (`issue.guid`, `issue.status`, `issue.priority`, `issue.assigned_role`) linked via `affects` relations to containers. | Supported |
| **ISO 9836** (Performance Standards — Area Basis) | Preserves area basis qualifiers (`net_floor_area`, `gross_floor_area`, `net_planned_area`, `gross_planned_area`) and never silently mixes planned vs. measured areas. | Supported |
| **EU AI Act (Reg. (EU) 2024/1689, Art. 14)** | Designed to support human oversight, not a compliance claim: AI is off by default (`--llm off`), loopback-only when opted in, proposals-only (`proposals.jsonl` with model/prompt hash/checks), never auto-resolves observed conflicts, and logs human decisions with `actor_role`, `rationale_code`, and `evidence_refs` into `decision_graph.json`. | Design aim, no conformance claim |
| **EU GDPR (Reg. (EU) 2016/679, Art. 4(5) & 5)** | Zero raw emails, person names, or absolute home paths permitted in `haparchida.card/1`; legal accountability preserved via salted role pseudonyms (`role:<role>#<12hex>`) and organization codes. | Design aim, no conformance claim |
| **EU EPBD 2024 / Digital Building Logbook (DBL)** | Neutral `eu_dbl_lifecycle` phase framing and deterministic ICDD/JSON-LD handover exports; domain-specific LCA/DPP/5D authoring lives in card-speaking sibling packages. | Phase preset and export only |

## 2. National Role-Code Packs, Phases & Conventions

| Jurisdiction | Based on | What `haparchida-aec-orchestrator` provides |
| :--- | :--- | :--- |
| **Germany (DE)** | **DIN SPEC 91391**, **HOAI LP 1–9**, **DIN 277**, **DHHN2016 / NHN** | `de_din_spec_91391` role table (`A`, `T`, `S`, `B`, `G`, …), DE level/status/area aliases (`EG`, `1. OG`, `OKFF`, `NRF`/`BGF`), `hoai_lp1_lp9` preset, `din_277` area standard, `dhhn2016` datum. |
| **United Kingdom (UK)** | **ISO 19650-2 UK NA (2018)**, **RIBA Plan of Work 2020**, **ODN** | `uk_na_2018` role table (`A`, `C`, `S`, `M`, `E`, `P`, `L`, `K`, `Z`, …), `riba_2020` preset, UK level codes (`00`, `01`, `B1`, `RF`, `M1`), `odn` datum. |
| **Switzerland (CH)** | **SIA 2051**, **SIA 112**, **m ü. M.** | `ch_sia_2051` role table, `sia_112` phase preset, multilingual DE/FR/IT level/status aliases, `ln02_ch` datum. |
| **Austria (AT)** | **ÖNORM A 6241-2**, **LM.VM 2023**, **m ü. A.** | `at_oenorm_a6241` role table, `lm_vm_2023` phase preset, `adria_at` datum. |
| **France (FR)** | **XP P07-150 / BIM France**, **NGF / IGN69** | `fr_xp_p07_150` role table, `RDC`, `R+1`, `R-1`, `SS-1`, `SHON`/`SDP` aliases, `ngf_ign69` datum. |
| **Netherlands (NL)** | **NL-ILS / Basis ILS**, **NAP** | `nl_ils` role table, `Begane Grond`, `BVO`/`GBO` aliases, `nap` datum. |
| **Pan-European / Other** | **EVRF2019**, **IPMS**, **US floor numbering** | `evrf2019` default datum, `ipms_1`, `ipms_2` and `ipms_3` area standards, optional `storey_numbering_convention: "us"` in `project_profile.json` (`1st Floor` → `00`), IT/ES/Nordic/PL level aliases. |

## 3. What Has Been Tested (Verified)

| Area | Verification Method | Result |
| :--- | :--- | :--- |
| **Card Contract Kit (`haparchida.card/1` & `context_v1.schema.json`)** | Unit tests + Draft 2020-12 `jsonschema` cross-check + byte-identical `contract check` across 4 repos (`cde`, `ifc`, `vectorpdf`, hub). | Verified |
| **European Golden Benchmark (`GLD01_EU`)** | Multi-building EN/DE/FR/NL synthetic workspace with 10 injected errors (revision/status/area/storey/cross-storey/SHA-256/CRS/Eastings/IDS/SHACL). | Verified (`10/10` errors, `P=1.00`, `R=1.00`, `0` wrong fills, byte-identical) |
| **Open Building Series Test (Duplex Apartment)** | Federated IFC2x3 models (Arch + MEP + Structural), derived CDE register, vector PDF drawings, BCF issues, Outlook notes, live `decide` & repeat `sync`. | Verified (`0` repeat events) |
| **Native Card Replacement & `--context` Feedback Loop** | Live converter cards replacing hub adapters + `--context` 0-echo loop verified across `cde-json`, `ifc-json`, and `vectorpdf-json`. | Verified |
| **ICDD `.icdd` & W3C BOT JSON-LD Export** | Deterministic ZIP/XML/JSON-LD generation and structural parsing checks. | Verified |
| **Local AI Adjudication & Loopback Guards** | Offline mocked adjudication (level codes, room matches, disciplines), verbatim grounding verifier (`verify.py`), non-loopback refusal, and `proposals.jsonl` caching. | Verified offline with a mocked model; one live run with a local model is in [test-results.md](test-results.md) |
| **Mail background (0.2.0)** | Unit tests with an example file shared with haparchida-outlook-markdown; a joint run of both tools (question, decision, newer mail, new answer); the Duplex project with and without the mail file; old and new versions of both tools in all four combinations. | Verified: the registry, the events, the status page and all 102 questions stay byte-identical with the mail file |
| **MCP Inspector Server & Agent Kit** | 21 MCP tools (including `query_issues`, `query_validations`, `get_decision_graph`, `search_claims`), 4 lifecycle hook `--self-test`s, `agent validate`, CLI drift checks. | Verified |

## 4. What Has NOT Been Tested / Known Limitations

| Area | Status | Notes / Risk |
| :--- | :--- | :--- |
| **Real projects with the national role-code packs (FR / NL / CH / AT / UK)** | Not tested on real commercial projects | Role tables, phase templates, and multilingual aliases are unit-tested and covered in `GLD01_EU`, not yet validated on live national CDE exports from France, Netherlands, Switzerland, Austria, or the UK. |
| **Live Commercial ICDD / Triple-Store Interoperability** | Not tested against third-party ICDD tools | `.icdd` XML/RDF structure is validated internally, not yet imported into commercial ICDD validators (e.g. RUB ICDD platform, Trimble Connect ICDD). |
| **Local AI on Real Multi-Building Projects** | Not tested | The automated tests use offline mocks. The only live run used one local model on one open single-building project (see [test-results.md](test-results.md)); other models and projects can give other results. |
| **Mail background on real mailboxes** | Invented mails only | How many hints are useful on a real project is not known yet. Statements marked "AI reading" can be wrong; check the mail before you decide. |
| **Interactive MCP Apps Host (Claude Desktop / VS Code)** | Not tested | Dashboard HTML/JS is tested via unit tests and standalone file rendering; live MCP Apps `ui/initialize` click-to-decide inside a host client has not been checked. |
| **Windows & Linux Runtime Execution** | Developed & tested on macOS | Pure Python stdlib code is written portably (with Windows path guards), but end-to-end tests have only run on macOS so far. |
| **Real IFC 4.3 Infrastructure Models (`IfcBridge`, `IfcRoad`, `IfcRailway`)** | Synthetic fixtures only | Facility subject mapping is unit-tested on synthetic manifests, not yet on large public IFC 4.3 infrastructure files. |
| **Non-Latin Scripts & Imperial Units** | Not tested / out of scope | Vocabularies cover Latin-script European languages and SI metric units (`m`, `m2`, `m3`). |
