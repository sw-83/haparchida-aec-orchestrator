# SPDX-License-Identifier: Apache-2.0
"""Scorer and report writer for the European Golden Benchmark (`GLD01_EU`)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from ..sync import run_sync
from .golden import build_golden_workspace


def _score_workspace(ws_root: Path, truth: dict[str, Any], *, llm: str = "off") -> dict[str, Any]:
    ts = str(truth.get("fixed_generated_at") or "2026-11-18T12:00:00Z")

    # Run sync twice with identical timestamp to prove determinism
    run_sync(ws_root, generated_at=ts, llm=llm)
    reg_bytes_1 = registry_path_for(ws_root).read_bytes()
    run_sync(ws_root, generated_at=ts, llm=llm)
    reg_bytes_2 = registry_path_for(ws_root).read_bytes()
    deterministic = reg_bytes_1 == reg_bytes_2

    registry = json.loads(reg_bytes_2.decode("utf-8"))

    # 1. Link precision & recall
    expected_pairs = {
        (item["container"], item["filename"]) for item in (truth.get("expected_links") or [])
    }
    observed_pairs: set[tuple[str, str]] = set()
    for ent in registry.get("entities") or []:
        if ent.get("type") != "container":
            continue
        for lk in ent.get("links") or []:
            if lk.get("filename"):
                observed_pairs.add((ent["key"], lk["filename"]))

    tp = len(expected_pairs & observed_pairs)
    link_precision = round(tp / len(observed_pairs), 4) if observed_pairs else (1.0 if not expected_pairs else 0.0)
    link_recall = round(tp / len(expected_pairs), 4) if expected_pairs else 1.0

    # 2. Injected error recall (E1..E10)
    questions = registry.get("open_questions") or []
    error_results: list[dict[str, Any]] = []
    for err in truth.get("injected_errors") or []:
        ekind = err["kind"]
        ekey = err["key"]
        matched = any(
            q.get("kind") == ekind and (not ekey or q.get("key") == ekey)
            for q in questions
        )
        error_results.append({
            "id": err["id"],
            "kind": ekind,
            "key": ekey,
            "detected": matched,
            "description": err.get("description", ""),
        })
    detected_errors = sum(1 for r in error_results if r["detected"])
    total_errors = len(error_results)
    conflict_recall = round(detected_errors / total_errors, 4) if total_errors else 1.0

    # 3. Completeness & wrong fills check (no conflict should ever be silently resolved without decision)
    wrong_fills = 0
    for ent in registry.get("entities") or []:
        for key, slot in (ent.get("resolved") or {}).items():
            # If two observed claims disagreed, state MUST be conflict (or historical/decided), never agreed
            if slot.get("state") == "agreed":
                claims = [c for c in ent.get("claims") or [] if c.get("key") == key and c.get("origin") != "context"]
                distinct = {json.dumps(c.get("value"), sort_keys=True) for c in claims if c.get("confidence") in ("exact", "high", "medium")}
                if len(distinct) > 1 and key != "discipline":
                    wrong_fills += 1

    agreed_or_single = sum(
        1
        for ent in registry.get("entities") or []
        for slot in (ent.get("resolved") or {}).values()
        if slot.get("state") in ("agreed", "single_source", "decided")
    )
    total_resolved = sum(len(ent.get("resolved") or {}) for ent in registry.get("entities") or [])
    completeness = round(agreed_or_single / total_resolved, 4) if total_resolved else 1.0

    thresholds = truth.get("thresholds") or {}
    checks = {
        "link_precision": link_precision >= float(thresholds.get("min_link_precision", 1.0)),
        "link_recall": link_recall >= float(thresholds.get("min_link_recall", 1.0)),
        "conflict_recall": conflict_recall >= float(thresholds.get("min_conflict_recall", 0.9)),
        "wrong_fills": wrong_fills <= int(thresholds.get("max_wrong_fills", 0)),
        "deterministic": deterministic if thresholds.get("require_deterministic", True) else True,
    }

    return {
        "schema": "haparchida.benchmark_result/1",
        "benchmark_id": truth.get("benchmark_id", "GLD01_EU"),
        "llm": llm,
        "passed": all(checks.values()),
        "metrics": {
            "link_precision": link_precision,
            "link_recall": link_recall,
            "conflict_recall": conflict_recall,
            "detected_errors": detected_errors,
            "total_injected_errors": total_errors,
            "completeness_ratio": completeness,
            "wrong_fills": wrong_fills,
            "deterministic": deterministic,
            "entity_count": len(registry.get("entities") or []),
            "open_question_count": len([q for q in questions if q.get("state") == "open"]),
        },
        "threshold_checks": checks,
        "injected_errors": error_results,
    }


def registry_path_for(ws_root: Path) -> Path:
    return ws_root / "_orchestrator" / "registry.json"


def _render_report_md(result: dict[str, Any]) -> str:
    m = result["metrics"]
    verdict = "PASS" if result["passed"] else "FAIL"
    lines = [
        f"# Golden Benchmark Report — `{result['benchmark_id']}` ({verdict})",
        "",
        f"- **Mode:** `--llm {result['llm']}` | **Verdict:** **{verdict}**",
        f"- **Link Precision / Recall:** `{m['link_precision']:.2%}` / `{m['link_recall']:.2%}`",
        f"- **Injected Error Recall:** `{m['detected_errors']}/{m['total_injected_errors']}` (`{m['conflict_recall']:.2%}`)",
        f"- **Wrong Fills:** `{m['wrong_fills']}` | **Deterministic:** `{m['deterministic']}`",
        f"- **Entities Reconciled:** `{m['entity_count']}` | **Open Questions:** `{m['open_question_count']}`",
        "",
        "## Injected Error Detection Matrix (E1–E10)",
        "",
        "| ID | Kind | Key | Detected | Description |",
        "| :--- | :--- | :--- | :---: | :--- |",
    ]
    for err in result["injected_errors"]:
        lines.append(
            f"| `{err['id']}` | `{err['kind']}` | `{err['key']}` | {'YES' if err['detected'] else 'NO'} | {err['description']} |"
        )
    lines.append("")
    return "\n".join(lines)


def run_benchmark(
    out_dir: str | Path | None = None,
    *,
    llm: str = "off",
) -> dict[str, Any]:
    """Run `GLD01_EU` end-to-end and write `benchmark_results.json` & `BENCHMARK_REPORT.md` when `out_dir` is given."""
    if out_dir is None:
        with tempfile.TemporaryDirectory() as tmp:
            ws_root = Path(tmp) / "GLD01_EU"
            truth = build_golden_workspace(ws_root)
            return _score_workspace(ws_root, truth, llm=llm)

    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    ws_root = target / "workspace"
    truth = build_golden_workspace(ws_root)
    result = _score_workspace(ws_root, truth, llm=llm)
    res_json = target / "benchmark_results.json"
    res_md = target / "BENCHMARK_REPORT.md"
    res_json.write_text(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    res_md.write_text(_render_report_md(result), encoding="utf-8")
    result["files"] = {"results_json": str(res_json), "report_md": str(res_md)}
    return result
