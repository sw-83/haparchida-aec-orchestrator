# Third-Party Notices

`haparchida-aec-orchestrator` is licensed under the **Apache License, Version 2.0** (see [LICENSE](./LICENSE)).

## Runtime dependencies
- **Python standard library**: Python Software Foundation License. The core and the card contract kit use the standard library only.

## Bundled documentation visualisation assets
- **Three.js r128 (Three.js Authors)** (`docs_repository_visualisation/_shared/lib/three.min.js`, see `_shared/lib/THREE-LICENSE.txt`): vendored client-side WebGL renderer for the offline 3D Data-Flow Layers view. URL: `https://github.com/mrdoob/three.js`; License: `MIT`.
- **Archify** (`tt-a1i/archify`): visualisation methodology (2D Dependency Star Map and 3D layered dependency representation) cited by `docs_repository_visualisation/`; no Archify runtime, CSS, or template code is bundled in this repository. URL: `https://github.com/tt-a1i/archify`; License: `Apache-2.0`.

## Optional dependencies
- **Model Context Protocol Python SDK (`mcp`)** 2.3 or later below 3, extra `[mcp]`: the inspector MCP server (`aec_orchestrator/mcp_server.py`), including its MCP Apps support; installed separately, not bundled. The dashboard page speaks the MCP Apps messages itself and bundles no SDK code. URL: `https://github.com/modelcontextprotocol/python-sdk`; License: `MIT`.
- **jsonschema**, extra `[dev]`: used only in tests, to check the kit's built-in validator against the reference implementation. URL: `https://github.com/python-jsonschema/jsonschema`; License: `MIT`.

## Related haparchida converters (external programs, not bundled)
- **haparchida-cde-json** 0.3.0: sibling converter for CDE registers; run as a separate program, the orchestrator reads its output files and shares the card contract (no code imports). URL: `https://doi.org/10.5281/zenodo.24955181`; License: `Apache-2.0`.
- **haparchida-ifc-json** 0.4.0: sibling converter for IFC models; run as a separate program, the orchestrator reads its output files and shares the card contract (no code imports). URL: `https://doi.org/10.5281/zenodo.24953387`; License: `Apache-2.0`.
- **haparchida-vectorpdf-json** 0.3.0: sibling converter for vector PDF drawings; run as a separate program, the orchestrator reads its output files and shares the card contract (no code imports). URL: `https://doi.org/10.5281/zenodo.24952017`; License: `Apache-2.0`.
- **haparchida-pdf-markdown** 0.9.2: optional external converter for non-CAD PDFs; called only as a separate program or MCP server, no code copied. URL: `https://doi.org/10.5281/zenodo.24876463` (`https://github.com/sw-83/haparchida-pdf-markdown`); License: `AGPL-3.0-only`.
- **haparchida-outlook-markdown** 0.11.0: optional converter for exported Outlook archives, run by the user; the orchestrator only reads the Markdown notes and the mail background it writes. URL: `https://doi.org/10.5281/zenodo.24875145`; License: `MIT`.
- **haparchida-dms_ecm-json**: optional future external repository for document management (DMS/ECM) exports (excluded from this release).
- The local-AI client (`aec_orchestrator/llm/client.py`) implements loopback-only enforcement, proxy-free requests, and local model discovery independently from scratch under Apache-2.0; **no code is copied from** `haparchida-pdf-markdown` (`AGPL-3.0-only`). The LLM-neutral agent kit references `haparchida-pdf-markdown` strictly as an optional external CLI/MCP server (`enabled: false` by default).

## Standards referenced
- **ISO 19650-1/-2** and the **BS EN ISO 19650-2 UK National Annex**: container naming fields, role codes, status and suitability codes, level codes.
- **DIN 277**: floor-area bases (NRF, BGF, NUF).
- **IFC (ISO 16739)**: `IfcBuildingStorey`, `IfcSpace`, `Qto_SpaceBaseQuantities`.
- **ISO 9836, IPMS and RICS**: names of floor-area bases.
- **ISO 21597-1/-2 (ICDD)** and **W3C BOT**: class and property names used in the exports.
- **buildingSMART IDS and BCF, ISO 7817 / EN 17412-1 (LOIN), W3C SHACL**: formats of the validation reports and issues that are read.
- **National standards and practice behind the role-code packs and presets**: DIN SPEC 91391, HOAI, RIBA Plan of Work 2020, SIA 112 and SIA 2051, ÖNORM A 6241-2, LM.VM 2023, XP P07-150, NL-ILS.

Only names and short codes are used; no text or tables of these standards are included.

## Test data
- **FZK-Haus** (`AC20-FZK-Haus.ifc`, sample model of KIT IAI): the test cards use its public identifiers and values (file hash, storey and space names, GlobalIds) as converted by `haparchida-ifc-json`. The model file itself is not included. URL: `https://github.com/ibpsa/project1-wp-2-2-bim/tree/master/IFC_Files/MISC`; License: `BSD-3-Clause-LBNL`.

- **Duplex Apartment** — Attribution: BSI (2020) "Duplex Apartment Test Files," buildingSMART International. URL: `https://github.com/buildingsmart-community/Community-Sample-Test-Files`; License: `CC-BY-4.0`. Used for the recorded test run in `docs/test-results.md`, with inputs derived from it (register, plan sheets, e-mail notes); neither the dataset nor the derived files are included.

All other test data is synthetic.
