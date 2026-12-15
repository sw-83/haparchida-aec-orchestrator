# haparchida AEC Data-Package Series — Architecture & Static Analysis

Offline, self-contained **two-section architecture and static code-analysis results** covering all **6 repositories** in the `haparchida` AEC data-package series (`haparchida-aec-orchestrator`, `haparchida-cde-json`, `haparchida-ifc-json`, `haparchida-vectorpdf-json`, optional `haparchida-pdf-markdown`, and optional `haparchida-outlook-markdown`).

![haparchida AEC Series — Architecture and 6-Repository Static Analysis Snapshot](series_analysis_snapshot.png)

## Open the Interactive Offline Page

Download the `haparchida-aec-orchestrator` repository and open [`index.html`](index.html) directly in any modern browser by double-clicking (`file://`-safe, zero server, zero network calls, zero telemetry).

## Contents

- **Section 1 · Repository & Series Structure:** Interactive system map (`Series Architecture`, `Hub Internal Modules`, `Pipeline Data-Flow`, `Workflow Sequences W1–W3`), click-to-trace upstream/downstream reach, component inspector, and 6-repository measured inventory.
- **Section 2 · Unified 6-Repository Static Analysis:** Real static Python `ast` + VBA procedure analysis across all 6 repositories (`24` modules, `183` source files, `1,460` functions/subs, `41,837` LOC, `441` internal imports, `8` cross-repo contract/handoff bridges, `0` cross-repo Python imports, `4/4` byte-identical `KIT.sha256` match on `1f48ec556406`):
  - **2D Dependency Star Map** — Single-ring radial view grouped by repository sectors (`L0`–`L6`) with unobstructed outward file spikes and curved interior linkages.
  - **3D Data-Flow Layers (`L0`–`L6`, WebGL)** — Stacked horizontal 3D strata from `L0` (`haparchida.card/1`) at the base up to `L6` (`outlook-markdown`) at the top.
  - **Repository Scope Filter & Workbench** — Filter dynamically across all 6 repositories or any individual repo; inspect architecture checks, McCabe complexity histogram, file:line findings, and searchable 183-file table.

## Files in This Folder

- [`index.html`](index.html) — Offline interactive two-section analysis page (`file://`-safe)
- [`series_analysis_snapshot.png`](series_analysis_snapshot.png) & [`series_analysis_snapshot.svg`](series_analysis_snapshot.svg) — Static high-resolution snapshots (metadata-stripped PNG)
- `data/series_analysis.js` — Offline analysis data bundle (`window.HAPARCHIDA_SERIES_DATA`)
- `ir/series_architecture.json`, `ir/series_dataflow.json`, `ir/series_walkthrough.json`, `ir/series_diagnosis.json` — Machine-readable JSON analysis outputs
- `_shared/series_viz.css` — Neutral light/dark stylesheet
- `_shared/lib/three.min.js`, `_shared/lib/THREE-LICENSE.txt` — Vendored Three.js (`MIT`) for the offline 3D view

## Citation

- Visualisation methodology inspired by **Archify** (`tt-a1i/archify`, Apache-2.0): <https://github.com/tt-a1i/archify>
- 3D WebGL rendering powered by **Three.js** (Three.js Authors, MIT): <https://github.com/mrdoob/three.js>
