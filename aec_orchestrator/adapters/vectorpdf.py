# SPDX-License-Identifier: Apache-2.0
"""vectorpdf-json adapter: one file card per drawing (`vectorpdf.drawing/1`): title block and rooms."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..contract import card_check
from ..monitor.collect import read_json
from . import claim, file_time, make_card, pointer, status_value, utc_z

SCHEMA = "vectorpdf.drawing/1"
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LEVEL_RE = re.compile(card_check.vocab()["level_code"]["pattern"])


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _title_block(page: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    for key in ("title_block", "plankopf"):
        block = page.get(key)
        if isinstance(block, dict) and isinstance(block.get("fields"), dict):
            return key, block["fields"]
    return "title_block", {}


def iso_level(container_id: str) -> str | None:
    iso = card_check.parse_iso19650(container_id)
    level = (iso or {}).get("level", "")
    return level if level and _LEVEL_RE.fullmatch(level) and level not in {"XX", "ZZ"} else None


def _raw_lines(page: dict[str, Any]) -> list[tuple[str, int, Any]]:
    """(block name, index, text) of the title block's lines."""
    block = "title_block" if page.get("title_block") else "plankopf"
    return [(block, i, line) for i, line in enumerate((page.get(block) or {}).get("raw_lines") or [])]


def _elevation_ffl(page: dict[str, Any], fields: dict[str, Any]) -> tuple[float, str, tuple] | None:
    for i, ev in enumerate(((page.get("entities") or {}).get("elevations")) or []):
        raw = ev.get("raw") or ev.get("text") if isinstance(ev, dict) else str(ev)
        parsed = card_check.parse_elevation(raw)
        if parsed and parsed.get("kind") == "ffl":
            return parsed["value_m"], parsed["raw"], ("entities", "elevations", i)
    for block, i, line in _raw_lines(page):
        parsed = card_check.parse_elevation(line)
        if parsed and parsed.get("kind") == "ffl":
            return parsed["value_m"], parsed["raw"], (block, "raw_lines", i)
    return None


def _doc_claims(d: dict[str, Any], page_index: int, block_key: str, fields: dict[str, Any], page: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    tb = ("pages", page_index, block_key, "fields")

    def add(key, value, raw, ev, confidence="high", origin="observed", unit=None, method=None):
        if value is None or value == "" or value == []:
            return
        out.append(
            claim(
                key,
                value,
                raw,
                method=method or f"adapter.vectorpdf:{'.'.join(str(p) for p in ev[2:] if not isinstance(p, int))}",
                evidence=pointer(*ev),
                confidence=confidence,
                origin=origin,
                unit=unit,
            )
        )

    plan = _text(fields.get("plan_id"))
    id_at = (*tb, "plan_id") if plan else ("logical_plan_candidate",)
    if plan:
        cid = card_check.container_key(plan)
        add("container_id", cid, fields.get("plan_id"), id_at)
    else:
        cid = card_check.container_key(d.get("logical_plan_candidate"))
        add("container_id", cid, d.get("logical_plan_candidate"), ("logical_plan_candidate",), "medium", "derived",
            method="adapter.vectorpdf:logical_plan_candidate")
    for field, value in (card_check.parse_iso19650(cid) or {}).items():
        add(f"iso19650.{field}", value, cid, id_at, "exact", "derived", method="adapter.vectorpdf:iso19650")
    add("revision", _text(fields.get("revision")).upper(), fields.get("revision"), (*tb, "revision"))
    file_revs = ((d.get("observed_metadata") or {}).get("filename_candidates") or {}).get("revision_candidates") or []
    if len(file_revs) == 1 and _text(file_revs[0]) and not _text(fields.get("revision")):
        add("revision", _text(file_revs[0]).upper(), file_revs[0],
            ("observed_metadata", "filename_candidates", "revision_candidates", 0), "medium", "derived",
            method="adapter.vectorpdf:filename_revision")
    raw_status = fields.get("status")
    add("status", status_value(raw_status), raw_status, (*tb, "status"))
    add("suitability", card_check.suitability_code(raw_status), raw_status, (*tb, "status"))
    issue = card_check.parse_date(fields.get("issue_date"))
    if issue:
        add("issue_date", issue, fields.get("issue_date"), (*tb, "issue_date"))
    scales = [card_check.parse_scale(s) for s in fields.get("scales") or [] if s]
    scales = sorted({s for s in scales if isinstance(s, int)})
    add("scale_denominators", scales, fields.get("scales"), (*tb, "scales"), unit="ratio")
    level = iso_level(cid)
    if level:
        add("level_code", level, cid, id_at, "medium", "derived", method="adapter.vectorpdf:iso19650.level")
    if page is not None:
        ffl = _elevation_ffl(page, fields)
        if ffl is not None:
            add("finished_floor_elevation_m", ffl[0], ffl[1], ("pages", page_index, *ffl[2]), "medium", "observed", unit="m",
                method="adapter.vectorpdf:elevation_ffl")
    return out


def _page_level(p: int, page: dict[str, Any], doc_level: str | None, doc_evidence: str) -> tuple[str | None, str]:
    """(level code, evidence) of one page."""
    bkey, fields = _title_block(page)
    plan = _text(fields.get("plan_id"))
    if plan:
        lvl = iso_level(card_check.container_key(plan))
        if lvl:
            return lvl, pointer("pages", p, bkey, "fields", "plan_id")
    for block, i, line in _raw_lines(page):
        parsed = card_check.parse_level_label(line)
        if parsed.get("code") and not parsed.get("ambiguous") and parsed.get("confidence") == "high":
            return parsed["code"], pointer("pages", p, block, "raw_lines", i)
    return doc_level, doc_evidence


def _rooms(d: dict[str, Any], doc_level: str | None, doc_evidence: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    subjects, relations = [], []
    pages = [p for p in d.get("pages") or [] if isinstance(p, dict)]
    used_refs: set[str] = set()
    for p, page in enumerate(pages):
        page_level, level_evidence = _page_level(p, page, doc_level, doc_evidence)
        seen_on_page: set[str] = set()
        for r, room in enumerate(((page.get("entities") or {}).get("rooms")) or []):
            number = _text((room or {}).get("room_id"))
            if not number or number in seen_on_page:
                continue
            seen_on_page.add(number)
            ref = f"room:{number}" if f"room:{number}" not in used_refs else f"room:p{p + 1}:{number}"
            used_refs.add(ref)
            ev = ("pages", p, "entities", "rooms", r)
            claims = [claim("space.number", number, room.get("room_id"), method="adapter.vectorpdf:rooms.room_id",
                            evidence=pointer(*ev, "room_id"), confidence="high")]
            if _text(room.get("name")):
                claims.append(claim("space.name", _text(room["name"]), room.get("name"), method="adapter.vectorpdf:rooms.name",
                                    evidence=pointer(*ev, "name"), confidence="medium"))
            area = card_check.parse_number(room.get("area_value_m2", room.get("area_m2")))
            if area is not None:
                basis, _ = card_check.match_phrase("area_basis", room.get("raw_line") or "")
                claims.append(claim("space.area_m2", card_check.round_si(area), room.get("area_m2"), unit="m2",
                                    method="adapter.vectorpdf:rooms.area_m2", evidence=pointer(*ev, "area_m2"),
                                    confidence="high", qualifiers={"area_basis": basis} if basis else None))
            if page_level:
                claims.append(claim("level_code", page_level, None, method="adapter.vectorpdf:iso19650.level",
                                    evidence=level_evidence, confidence="medium", origin="derived"))
            subjects.append({"ref": ref, "type": "space", "claims": claims})
            relations.append({"from": ref, "rel": "shown_on", "to": "doc"})
    return subjects, relations


def build(ws: Any) -> list[tuple[dict[str, Any], str]]:
    folder = ws.path(ws.output_rel("vectorpdf", "vectorpdf_out"))
    if not folder.is_dir():
        return []
    cards = []
    for path in sorted(folder.glob("*.json")):
        d = read_json(path, ("vectorpdf.drawing/",))
        if not isinstance(d, dict) or d.get("schema") != SCHEMA:
            continue
        pages = [p for p in d.get("pages") or [] if isinstance(p, dict)]
        page_index, block_key, fields = 0, "title_block", {}
        for i, page in enumerate(pages):
            block_key, fields = _title_block(page)
            if fields:
                page_index = i
                break
        first_page = pages[page_index] if pages else None
        doc = {"ref": "doc", "type": "container", "claims": _doc_claims(d, page_index, block_key, fields, first_page)}
        cid_claim = next((c for c in doc["claims"] if c["key"] == "container_id"), {"value": "", "evidence": ""})
        cid = cid_claim["value"]
        room_subjects, relations = _rooms(d, iso_level(cid), cid_claim["evidence"])
        sha = _text(d.get("sha256")).lower()
        own_sha = card_check.sha256_file(path)
        filename = Path(_text(d.get("source_filename")).replace("\\", "/")).name or path.with_suffix(".pdf").name
        cards.append(
            (
                make_card(
                    schema=SCHEMA,
                    generated_at=utc_z(d.get("ingested_at")) or file_time(path),
                    kind="file",
                    filename=filename,
                    sha256=sha if _SHA_RE.match(sha) else own_sha,
                    size_bytes=None,
                    media_type="application/pdf",
                    native_path=ws.rel(path),
                    subjects=[doc] + room_subjects,
                    relations=relations,
                    warnings=[] if _SHA_RE.match(sha) else ["source sha256 missing; fallback hash used (not eligible for T1 hash linking)"],
                ),
                ws.rel(path),
            )
        )
    return cards
