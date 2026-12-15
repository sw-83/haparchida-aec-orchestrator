# Workflow 05: Card Contract Kit Maintenance

## Goal

Update the canonical `haparchida.card/1` contract kit safely and keep every converter repository's byte-identical copy and hash pin synchronized.

## Binding Rule

**Never edit a `<converter>/<pkg>/contract/` copy directly.** Edit only the canonical copy inside `haparchida-aec-orchestrator/aec_orchestrator/contract/`, then propagate via `contract manifest` and `contract export`.

## Steps

1. **Edit canonical kit files** in `aec_orchestrator/contract/` (if a schema or vocabulary change is genuinely needed).

2. **Recompute `KIT.sha256` and print the new hash:**
   ```bash
   haparchida-aec-orchestrator contract manifest
   haparchida-aec-orchestrator contract verify
   ```

3. **Update `contract_pin.py` in `haparchida-aec-orchestrator`:**
   Set `EXPECTED_KIT_SHA256` to the printed hash.

4. **Export to each converter repository and update its `contract_pin.py`:**
   ```bash
   haparchida-aec-orchestrator contract export --to /path/to/haparchida-cde-json/cde_json/contract
   haparchida-aec-orchestrator contract export --to /path/to/haparchida-ifc-json/ifc_json/contract
   haparchida-aec-orchestrator contract export --to /path/to/haparchida-vectorpdf-json/vectorpdf_json/contract
   ```

5. **Verify all copies and pins:**
   ```bash
   haparchida-aec-orchestrator contract check --repo \
     /path/to/haparchida-cde-json \
     /path/to/haparchida-ifc-json \
     /path/to/haparchida-vectorpdf-json
   ```

6. **Run unit tests:**
   ```bash
   python3 -m unittest discover -s tests -v
   ```
