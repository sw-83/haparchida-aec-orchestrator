# SPDX-License-Identifier: Apache-2.0
"""Proposal runner & append-only `_orchestrator/proposals.jsonl` ledger (record of AI proposals for human oversight)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from .. import __version__
from ..contract import card_check
from ..llm.client import LocalLlmClient
from .tasks import PROMPT_HASH, SYSTEM_PROMPT, build_tasks
from .verify import verify_proposal

PROPOSALS_FILE = "proposals.jsonl"
PROPOSAL_SCHEMA = "haparchida.proposal/1"


def proposals_path(ws: Any) -> Path:
    return ws.orchestrator_dir / PROPOSALS_FILE


def load_proposals(ws: Any) -> list[dict[str, Any]]:
    path = proposals_path(ws)
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
            if isinstance(rec, dict):
                out.append(rec)
        except ValueError:
            continue
    return out


def _append_proposals(ws: Any, records: list[dict[str, Any]]) -> int:
    if not records:
        return 0
    path = proposals_path(ws)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
    return len(records)


def run_adjudication(
    ws: Any,
    registry: dict[str, Any],
    *,
    backend: str = "lmstudio",
    generated_at: str | None = None,
    llm_call: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
    model_name: str | None = None,
) -> dict[str, Any]:
    """Run bounded local AI adjudication on `registry` with `(input_sha256, model)` caching.

    `llm_call` may be injected in tests (pure offline mock); otherwise creates a loopback-only
    `LocalLlmClient(backend=backend)`.
    """
    tasks = build_tasks(registry)
    if not tasks:
        return {
            "tasks_evaluated": 0,
            "proposals_appended": 0,
            "proposals_total": 0,
            "verified": 0,
            "pending": 0,
            "rejected": 0,
            "proposals": [],
        }

    existing = load_proposals(ws)
    # Never serve stale prompt versions or transient local-LLM-unreachable errors from cache.
    cache = {
        (p.get("input_sha256"), p.get("model")): p
        for p in existing
        if p.get("prompt_hash") == PROMPT_HASH
        and (p.get("checks") or {}).get("llm_reachable") is not False
    }

    client = None
    if llm_call is None:
        client = LocalLlmClient(backend=backend, model=model_name)
        resolved_model = client.discover_model()

        def _invoke(sys_p: str, user_p: dict[str, Any]) -> dict[str, Any]:
            return client.chat_json(sys_p, user_p)

        invoke = _invoke
    else:
        resolved_model = model_name or "mock-local-model"
        invoke = llm_call

    ts = card_check.resolve_generated_at(generated_at or registry.get("generated_at"))
    new_records: list[dict[str, Any]] = []
    used_proposals: list[dict[str, Any]] = []

    for task in tasks:
        cache_key = (task["input_sha256"], resolved_model)
        if cache_key in cache:
            used_proposals.append(cache[cache_key])
            continue

        user_payload = {
            "task": task["task"],
            "target": task["target"],
            "candidates": task["candidates"],
            "context_text": task["context_text"],
        }
        try:
            call_res = invoke(SYSTEM_PROMPT, user_payload)
            if not isinstance(call_res, dict):
                raise ValueError("LLM adjudication call must return a dict")
            raw_resp = call_res.get("response")
            if not isinstance(raw_resp, dict):
                raise ValueError("LLM adjudication response must be a JSON object")
            used_model = str(call_res.get("model") or resolved_model)
        except Exception as exc:
            rec = {
                "schema": PROPOSAL_SCHEMA,
                "proposal_id": "P-" + card_check.stable_hash(task["input_sha256"], resolved_model, "error", length=12),
                "ai_system_id": f"haparchida-aec-orchestrator/{__version__}",
                "backend": backend,
                "model": resolved_model,
                "task": task["task"],
                "target": task["target"],
                "prompt_hash": PROMPT_HASH,
                "input_sha256": task["input_sha256"],
                "proposed_value": None,
                "evidence_quote": "",
                "rationale": f"local_llm_error: {exc}",
                "checks": {"llm_reachable": False},
                "all_checks_passed": False,
                "human_oversight_required": True,
                "data_sovereignty_tier": "local_loopback",
                "state": "rejected",
                "generated_at": ts,
            }
            new_records.append(rec)
            used_proposals.append(rec)
            continue

        ver = verify_proposal(task, raw_resp)
        rec = {
            "schema": PROPOSAL_SCHEMA,
            "proposal_id": "P-" + card_check.stable_hash(task["input_sha256"], used_model, str(raw_resp.get("proposed_value")), length=12),
            "ai_system_id": f"haparchida-aec-orchestrator/{__version__}",
            "backend": backend,
            "model": used_model,
            "task": task["task"],
            "target": task["target"],
            "prompt_hash": PROMPT_HASH,
            "input_sha256": task["input_sha256"],
            "proposed_value": raw_resp.get("proposed_value"),
            "evidence_quote": str(raw_resp.get("evidence_quote") or ""),
            "rationale": str(raw_resp.get("rationale") or ""),
            "checks": ver["checks"],
            "all_checks_passed": ver["all_checks_passed"],
            "human_oversight_required": True,
            "data_sovereignty_tier": "local_loopback",
            "state": ver["state"],
            "generated_at": ts,
        }
        new_records.append(rec)
        used_proposals.append(rec)
        cache[(task["input_sha256"], used_model)] = rec

    appended = _append_proposals(ws, new_records)
    return {
        "tasks_evaluated": len(tasks),
        "proposals_appended": appended,
        "proposals_total": len(used_proposals),
        "verified": sum(1 for p in used_proposals if p["state"] == "proposed_verified"),
        "pending": sum(1 for p in used_proposals if p["state"] == "proposed_pending"),
        "rejected": sum(1 for p in used_proposals if p["state"] == "rejected"),
        "proposals": used_proposals,
    }
