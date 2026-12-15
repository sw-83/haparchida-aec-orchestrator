# Workflow 03: Reconcile Metadata & Resolve Conflicts

## Goal

Reconcile observations from all converters into `<PROJECT_DIR>/_orchestrator/`, surface disagreements for human decision, and feed accepted context back without echo loops.

> Note: cde-json, ifc-json and vectorpdf-json write their own cards. For pdf-markdown records, e-mail notes, validation reports and outputs without a card, the hub's adapters build the card (marked `hub-adapter`).

## Steps

1. **Validate all cards before reconciliation:**
   ```bash
   haparchida-aec-orchestrator validate /path/to/project
   ```
   If no converter wrote a card, `validate` exits 1 with `no card files found`; that is expected when only adapter sources exist, because `sync` builds adapter cards itself.

2. **Run deterministic reconciliation (AI off):**
   ```bash
   haparchida-aec-orchestrator sync /path/to/project --llm off
   ```
   It writes `registry.json`, appends to `events.jsonl` and regenerates `_status.md` in `<PROJECT_DIR>/_orchestrator/`. A second run on unchanged inputs changes nothing.

3. **Review generated status report (read-only):**
   Open `<PROJECT_DIR>/_orchestrator/_status.md`. Never edit it by hand.
   - Review **Open questions** (conflicts between confident claims from different sources, ambiguous links, changed content, storey levels).
   - Review **Stale or invalid cards**, **Unmatched** files, containers and rooms.
   - `haparchida-aec-orchestrator questions --project /path/to/project` lists the same questions together with the converters' own.

4. **Present conflicts to the human:**
   For each open question `Q-...`, display:
   - Entity key and claim key (e.g., `status`, `space.area_m2`, `level_code`)
   - Competing values, raw strings, producer tools, source hashes, and evidence pointers
   - Wait for explicit human instruction; **never auto-resolve a conflict**.

5. **Record human decisions:**
   ```bash
   haparchida-aec-orchestrator decide --project /path/to/project Q-12345678 --value shared
   ```
   Then run `sync` again: the answer becomes the resolved value (`decided`) and an event of type `decision` is appended.

6. **Run `--context` feedback pass and verify idempotency:**
   Re-run converters with `--context /path/to/project/_orchestrator/registry.json`, then re-run `sync --llm off`. Confirm 0 new events are appended and `origin: "context"` claims do not create circular agreement.

7. **Run session-stop consistency hook:**
   ```bash
   haparchida-aec-orchestrator agent hook session-stop --project /path/to/project
   ```
