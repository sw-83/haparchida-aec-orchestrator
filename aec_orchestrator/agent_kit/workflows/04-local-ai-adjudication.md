# Workflow 04: Opt-In Local AI Adjudication (Loopback-Only, Proposals-Only)

## Goal

Use a local OpenAI-compatible model (LM Studio, Ollama, or another loopback server) to propose values for ambiguous level labels, unmatched rooms, or missing disciplines while keeping deterministic verification and human approval in control.

> Off by default; you turn it on with `sync --llm lmstudio|ollama|openai`. The loopback-only client (`aec_orchestrator/llm/client.py`), deterministic verifier (`aec_orchestrator/adjudicate/verify.py`), and pre-action guard hook (`safety_and_privacy_guard.py`) enforce these boundaries in code.

## Hard Safety Constraints

1. **Loopback only:** `HAPARCHIDA_AEC_ORCHESTRATOR_LLM_URL` must target `127.0.0.1`, `::1`, or `localhost`. Any remote host is refused before a request is sent.
2. **No personal data:** Never send person names, emails, or absolute user paths to the model.
3. **Deterministic settings:** `temperature = 0`, closed candidate set, verbatim evidence quote required, cached by `(input_sha, model)`.
4. **Proposals only:** AI never overwrites an observed value and never resolves a conflict between two confident sources.

## Steps

1. **Verify endpoint with the neutral pre-action guard:**
   ```bash
   python3 -m aec_orchestrator.agent_kit.hooks.safety_and_privacy_guard \
     --url http://127.0.0.1:1234/v1
   ```
   Confirm `decision == "allow"`.

2. **Run deterministic baseline first (`--llm off`):**
   Establish reproducible baseline metrics before enabling local AI.

3. **Run opt-in local AI pass:**
   ```bash
   haparchida-aec-orchestrator sync /path/to/project --llm lmstudio
   ```

4. **Review deterministic verification & pending proposals:**
   - Proposals that pass all applicable deterministic checks (`closed_set`, `evidence_verbatim`, `numbers_grounded`, tolerances, `no_contradiction`) are marked `proposed_verified` with `proposed_by: llm:<model>`.
   - Proposals that fail a check other than `closed_set` or `no_contradiction` are marked `proposed_pending`; those two failures reject the proposal.
   - Both kinds stay at confidence `low` and open an info question in `_status.md`. Approve with `decide <question> --value <value>` or reject with `decide <question> --dismiss`, then run `sync` again. Converters do not use the value through `--context` before you approve it.
