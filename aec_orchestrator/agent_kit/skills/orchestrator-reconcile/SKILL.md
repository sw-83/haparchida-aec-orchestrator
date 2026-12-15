---
name: orchestrator-reconcile
description: Validate haparchida.card/1 cards, verify contract kit checksums across converter repositories, and orchestrate provenance-preserving metadata reconciliation under the 8 binding CARD_SPEC rules.
---

# Orchestrator Card Validation & Reconciliation (`haparchida-aec-orchestrator`)

Use this skill to verify converter cards, enforce kit integrity, and coordinate cross-tool reconciliation.

## Step 1: Verify Agent Kit & Card Contract Integrity

```bash
haparchida-aec-orchestrator contract verify
haparchida-aec-orchestrator agent validate
```

When checking sibling converter repositories that carry contract kit copies:

```bash
haparchida-aec-orchestrator contract check --repo /path/to/haparchida-cde-json /path/to/haparchida-ifc-json /path/to/haparchida-vectorpdf-json
```

## Step 2: Validate All Cards in a Project Workspace

```bash
haparchida-aec-orchestrator validate /path/to/project
```

If no converter wrote a card, `validate` exits 1 with `no card files found`; that is expected when only pdf-markdown records or e-mail notes exist.

Every `*.card.json` must pass schema, vocabulary, provenance, and privacy checks (zero absolute paths, zero emails, zero person names).

## Step 3: Reconcile & Handle Conflicts

1. Run deterministic reconciliation first (`--llm off`): `haparchida-aec-orchestrator sync /path/to/project --llm off`. For outputs without a card, the hub's adapters build it.
2. Read `_orchestrator/_status.md` (never edit by hand).
3. Surface every open conflict to the user with both competing values, their tools, source hashes, and evidence pointers. Never auto-resolve conflicts.
4. Record explicit user decisions via `haparchida-aec-orchestrator decide --project /path/to/project Q-... --value ...` (see the `orchestrator-monitor` skill); the next `sync` applies them.
5. Feed `_orchestrator/registry.json` back into converters via `--context` and confirm a second `sync` is idempotent (0 new events).
