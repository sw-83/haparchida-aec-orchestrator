# SPDX-License-Identifier: Apache-2.0
"""pdf-markdown adapter: one file card per catalog record (container ID and revision from the file name).

pdf-markdown (AGPL-3.0-only) is never imported: the adapter reads only the JSON
files it writes (`_library/catalog.jsonl` and the records).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..contract import card_check
from ..monitor.collect import read_json, read_jsonl
from . import claim, file_time, make_card, pointer

SCHEMA = "pdf_markdown.document/1"
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def build(ws: Any) -> list[tuple[dict[str, Any], str]]:
    root = ws.path(ws.output_rel("pdf_markdown", "pdf_markdown_out"))
    catalog = root / "_library" / "catalog.jsonl"
    if not catalog.is_file():
        return []
    cards = []
    for i, row in enumerate(read_jsonl(catalog)):
        rel = _text(row.get("record"))
        if not rel:
            continue
        try:
            record_path = (root / rel).resolve()
            record_path.relative_to(root.resolve())
        except (OSError, ValueError):
            continue
        record = read_json(record_path, ("pdf_markdown.document/",)) if record_path.is_file() else None
        if not isinstance(record, dict) or record.get("schema") != SCHEMA:
            continue
        source = record.get("source") if isinstance(record.get("source"), dict) else {}
        filename = Path(_text(source.get("file") or row.get("source") or (_text(row.get("slug")) + ".pdf")).replace("\\", "/")).name
        sha = _text(source.get("sha256") or row.get("sha256")).lower()
        claims = []
        cid, rev = card_check.container_from_filename(filename)
        if card_check.parse_iso19650(cid):
            cid = card_check.container_key(cid)
            claims.append(claim("container_id", cid, filename, method="adapter.pdf_markdown:source.file",
                                evidence=pointer("source", "file"), confidence="medium", origin="derived"))
            for field, value in card_check.parse_iso19650(cid).items():
                claims.append(claim(f"iso19650.{field}", value, cid, method="adapter.pdf_markdown:iso19650",
                                    evidence=pointer("source", "file"), confidence="exact", origin="derived"))
            if rev:
                claims.append(claim("revision", rev, filename, method="adapter.pdf_markdown:filename_revision",
                                    evidence=pointer("source", "file"), confidence="medium", origin="derived"))
        if _text(record.get("title")):
            claims.append(claim("title", _text(record["title"]), record.get("title"), method="adapter.pdf_markdown:title",
                                evidence=pointer("title"), confidence="medium"))
        updated = _text(record.get("updated"))
        generated = (updated + "T00:00:00Z") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", updated) else file_time(record_path)
        cards.append(
            (
                make_card(
                    schema=SCHEMA,
                    generated_at=generated,
                    kind="file",
                    filename=filename,
                    sha256=sha if _SHA_RE.match(sha) else card_check.sha256_file(record_path),
                    size_bytes=None,
                    media_type="application/pdf",
                    native_path=ws.rel(record_path),
                    subjects=[{"ref": "doc", "type": "container", "claims": claims}],
                    warnings=[] if _SHA_RE.match(sha) else ["source sha256 missing; fallback hash used (not eligible for T1 hash linking)"],
                ),
                ws.rel(record_path),
            )
        )
    return cards
