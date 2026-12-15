# SPDX-License-Identifier: Apache-2.0
"""Deterministic verification adapter: IDS 1.0 XML/JSON, LOIN XML, and SHACL JSON-LD reports.

Scans `validation_out/` and `raw/validation/` (when present) and builds `haparchida.card/1`
cards with `validation_check` subjects (`validation.standard`, `validation.status`,
`validation.rule_id`) and `validates` relations. Standard library only.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from ..contract import card_check
from . import claim, file_time, make_card, pointer

SCHEMA = "validation.report/1"
_VALID_STATUS = {"pass", "fail", "warn", "not_applicable"}
_STATUS_MAP = {
    "pass": "pass",
    "passed": "pass",
    "true": "pass",
    "ok": "pass",
    "conforms": "pass",
    "fail": "fail",
    "failed": "fail",
    "false": "fail",
    "error": "fail",
    "violation": "fail",
    "warn": "warn",
    "warning": "warn",
    "not_applicable": "not_applicable",
    "skipped": "not_applicable",
    "na": "not_applicable",
}
_SAFE_ID_RE = re.compile(r"[^A-Za-z0-9._:/-]+")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_ABS_PATH_RE = re.compile(r"^(?:/(?:Users|home|root|var|tmp|private|Volumes|mnt|opt|etc)/|[A-Za-z]:[\\/]|\\\\)")


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _jsonld_str(value: Any) -> str:
    """Extract string value from a plain scalar or W3C JSON-LD `{@id}` / `{@value}` node."""
    if isinstance(value, dict):
        for k in ("@id", "@value", "id", "name"):
            if value.get(k) is not None:
                return _text(value[k])
        return ""
    if isinstance(value, list) and value:
        return _jsonld_str(value[0])
    return _text(value)


def _safe_str(value: str) -> str:
    """Redact emails and strip absolute paths before embedding into a card."""
    cleaned = _EMAIL_RE.sub("[redacted-email]", value)
    if _ABS_PATH_RE.match(cleaned):
        return Path(cleaned.replace("\\", "/")).name
    return cleaned


def _norm_status(raw: Any) -> str:
    if isinstance(raw, bool):
        return "pass" if raw else "fail"
    key = _text(raw).lower().replace("-", "_").replace(" ", "_")
    return _STATUS_MAP.get(key, "warn")


def _slug(raw: str, fallback: str) -> str:
    cleaned = _SAFE_ID_RE.sub("_", raw.strip()).strip("_")
    return cleaned[:80] or fallback


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _parse_json_report(path: Path) -> tuple[str, list[dict[str, Any]], str | None]:
    """Parse ifctester / IDS JSON, LOIN JSON, or SHACL JSON-LD validation reports."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "other", [], None
    if not isinstance(data, dict):
        return "other", [], None

    target_container = _text(data.get("container_id") or data.get("target_container") or data.get("model")) or None

    # 1. SHACL ValidationReport JSON-LD
    graph = data.get("@graph")
    if data.get("@type") == "sh:ValidationReport" or "sh:conforms" in data or isinstance(graph, list):
        nodes = graph if isinstance(graph, list) else [data]
        checks: list[dict[str, Any]] = []
        conforms: bool | None = None
        for idx, node in enumerate(nodes):
            if not isinstance(node, dict):
                continue
            if "sh:conforms" in node:
                val = node["sh:conforms"]
                if isinstance(val, dict) and "@value" in val:
                    val = val["@value"]
                conforms = val if isinstance(val, bool) else _norm_status(val) == "pass"
            ntype = _jsonld_str(node.get("@type"))
            if "ValidationResult" in ntype or "sh:resultMessage" in node or "sh:sourceShape" in node:
                sev = _jsonld_str(node.get("sh:resultSeverity") or "Violation").lower()
                st = "warn" if "warning" in sev or "info" in sev else "fail"
                rule = _jsonld_str(node.get("sh:sourceShape") or node.get("sh:sourceConstraintComponent")) or f"shacl_{idx}"
                checks.append({
                    "rule_id": rule,
                    "status": st,
                    "raw_status": sev or "violation",
                    "evidence": pointer("results", idx),
                })
        if not checks and conforms is not None:
            checks.append({
                "rule_id": f"shacl:{path.stem}",
                "status": "pass" if conforms else "fail",
                "raw_status": str(conforms),
                "evidence": pointer("sh:conforms"),
            })
        return "shacl", checks, target_container

    # 2. buildingSMART ifctester / IDS JSON report (specifications[])
    if isinstance(data.get("specifications"), list):
        checks = []
        for idx, spec in enumerate(data["specifications"]):
            if not isinstance(spec, dict):
                continue
            rule = _text(spec.get("id") or spec.get("identifier") or spec.get("name") or f"spec_{idx}")
            raw_st = spec.get("status")
            if raw_st is None and "failed_entities" in spec:
                raw_st = len(spec.get("failed_entities") or []) == 0
            checks.append({
                "rule_id": rule,
                "status": _norm_status(raw_st),
                "raw_status": str(raw_st),
                "evidence": pointer("specifications", idx),
            })
        return "ids", checks, target_container

    # 3. Generic haparchida / LOIN / IDS check list (`checks[]` or `rules[]`)
    items = data.get("checks") if isinstance(data.get("checks"), list) else data.get("rules")
    if isinstance(items, list):
        std_raw = _text(data.get("standard") or data.get("schema") or "ids").lower()
        std = "loin" if "loin" in std_raw else "shacl" if "shacl" in std_raw else "bsdd" if "bsdd" in std_raw else "ids"
        checks = []
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            rule = _text(item.get("rule_id") or item.get("id") or item.get("name") or f"rule_{idx}")
            raw_st = item.get("status") if "status" in item else item.get("passed")
            checks.append({
                "rule_id": rule,
                "status": _norm_status(raw_st),
                "raw_status": str(raw_st),
                "evidence": pointer("checks", idx),
                "container_id": _text(item.get("container_id")) or target_container,
            })
        return std, checks, target_container

    return "other", [], target_container


def _parse_xml_report(path: Path) -> tuple[str, list[dict[str, Any]], str | None]:
    """Parse buildingSMART IDS 1.0 XML (`<ids>` / `<specification>`) or LOIN XML files."""
    try:
        root = ET.fromstring(path.read_text(encoding="utf-8"))
    except (OSError, ET.ParseError):
        return "other", [], None
    root_name = _local_tag(root.tag)
    std = "loin" if "loin" in root_name or "loin" in path.name.lower() else "ids"
    checks: list[dict[str, Any]] = []
    target_container: str | None = root.attrib.get("containerId") or root.attrib.get("container_id")

    for idx, elem in enumerate(root.iter()):
        tag = _local_tag(elem.tag)
        if tag in ("specification", "requirement", "check", "rule"):
            rule = _text(elem.attrib.get("identifier") or elem.attrib.get("id") or elem.attrib.get("name") or f"{tag}_{idx}")
            raw_st = elem.attrib.get("status") or elem.attrib.get("result")
            if raw_st is None:
                # Specification definition without an execution status -> not_applicable until evaluated
                raw_st = "not_applicable"
            checks.append({
                "rule_id": rule,
                "status": _norm_status(raw_st),
                "raw_status": str(raw_st),
                "evidence": pointer(tag, idx),
            })
    return std, checks, target_container


def _report_files(ws: Any) -> list[Path]:
    found: list[Path] = []
    for rel in ("validation_out", "raw/validation"):
        try:
            folder = ws.path(rel)
        except ValueError:
            continue
        if not folder.is_dir():
            continue
        for p in sorted(folder.rglob("*")):
            if not p.is_file():
                continue
            low = p.name.lower()
            if low.endswith(".card.json"):
                continue
            if low.endswith((".json", ".jsonld", ".xml")):
                found.append(p)
    return found


def build(ws: Any) -> list[tuple[dict[str, Any], str]]:
    """Build `haparchida.card/1` cards from IDS / LOIN / SHACL validation reports in the workspace."""
    cards: list[tuple[dict[str, Any], str]] = []
    for path in _report_files(ws):
        if path.suffix.lower() == ".xml":
            std, checks, default_container = _parse_xml_report(path)
            media_type = "application/xml"
        else:
            std, checks, default_container = _parse_json_report(path)
            media_type = "application/ld+json" if path.suffix.lower() == ".jsonld" else "application/json"

        if not checks:
            continue

        subjects: list[dict[str, Any]] = []
        relations: list[dict[str, Any]] = []
        used_refs: set[str] = set()

        for idx, chk in enumerate(checks):
            rule_id = _safe_str(_text(chk.get("rule_id"))) or f"rule_{idx}"
            base_ref = f"validation_check:{_slug(path.stem, 'report')}:{_slug(rule_id, str(idx))}"
            ref = base_ref if base_ref not in used_refs else f"{base_ref}_{idx}"
            used_refs.add(ref)
            status = chk["status"] if chk["status"] in _VALID_STATUS else "warn"
            raw_status = _safe_str(_text(chk.get("raw_status", status))) or status
            claims = [
                claim("validation.standard", std, std, method="adapter.validation:standard",
                      evidence=chk["evidence"], confidence="exact"),
                claim("validation.rule_id", rule_id, rule_id, method="adapter.validation:rule_id",
                      evidence=chk["evidence"], confidence="exact"),
                claim("validation.status", status, raw_status, method="adapter.validation:status",
                      evidence=chk["evidence"], confidence="exact"),
            ]
            cid = _safe_str(_text(chk.get("container_id") or default_container))
            if cid and not _EMAIL_RE.search(cid) and not _ABS_PATH_RE.match(cid):
                cid_key = card_check.container_key(cid)
                claims.append(
                    claim("x.validation.target_container", f"container:{cid_key}", cid,
                          method="adapter.validation:target_container", evidence=chk["evidence"], confidence="high")
                )
            subjects.append({"ref": ref, "type": "validation_check", "claims": claims})

        stat = path.stat()
        cards.append(
            (
                make_card(
                    schema=SCHEMA,
                    generated_at=file_time(path),
                    kind="file",
                    filename=path.name,
                    sha256=card_check.sha256_file(path),
                    size_bytes=stat.st_size,
                    media_type=media_type,
                    native_path=ws.rel(path),
                    subjects=subjects,
                    relations=relations,
                ),
                ws.rel(path),
            )
        )
    return cards
