# SPDX-License-Identifier: Apache-2.0
"""Hub adapters: `haparchida.card/1` cards built from the converters' native outputs.

For sources without a converter card (pdf-markdown records, e-mail notes, validation
reports, outputs of older converter versions), these adapters read the native output
and build one card per source. An adapter card says who built it:

* `producer.tool` is `haparchida-aec-orchestrator` and `producer.schema` is the
  converter's native schema (for example `cde.project/1`);
* its warnings start with `hub-adapter:`;
* the registry lists it with `producer_kind: "hub-adapter"`.

A card that a converter writes itself for the same source replaces the adapter
card (see `sync.discover`). Adapters only read; they never write files.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .. import __version__
from ..contract import card_check

HUB_TOOL = "haparchida-aec-orchestrator"
ADAPTER_WARNING = (
    "hub-adapter: built by haparchida-aec-orchestrator from the converter's native output; "
    "a card written by the converter itself replaces it"
)
SCHEMA_TO_CONVERTER = {
    "cde.project/1": "haparchida-cde-json",
    "ifc.manifest/1": "haparchida-ifc-json",
    "vectorpdf.drawing/1": "haparchida-vectorpdf-json",
    "pdf_markdown.document/1": "haparchida-pdf-markdown",
    "outlook_markdown.note/1": "haparchida-outlook-markdown",
    "validation.report/1": "haparchida-validation-report",
}
_METHOD_SAFE = re.compile(r"[^A-Za-z0-9_.:()*+/ -]")


def utc_z(value: Any) -> str | None:
    """A zoned timestamp as RFC 3339 UTC with Z; None for naive or unreadable values."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def file_time(path: Path) -> str:
    """The file's modification time in UTC (stable while the file is unchanged)."""
    ts = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).replace(microsecond=0)
    return ts.strftime("%Y-%m-%dT%H:%M:%SZ")


def claim(
    key: str,
    value: Any,
    raw: Any,
    *,
    method: str,
    evidence: str,
    confidence: str,
    origin: str = "observed",
    unit: str | None = None,
    qualifiers: dict[str, Any] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "key": key,
        "value": value,
        "raw": raw,
        "origin": origin,
        "method": _METHOD_SAFE.sub("_", method),
        "evidence": evidence,
        "confidence": confidence,
    }
    if unit is not None:
        out["unit"] = unit
    if qualifiers:
        out["qualifiers"] = qualifiers
    return out


def pointer(*parts: Any) -> str:
    """JSON pointer into the native output, as card evidence (`native:/a/0/b`)."""
    escaped = [str(p).replace("~", "~0").replace("/", "~1") for p in parts]
    return "native:/" + "/".join(escaped)


def make_card(
    *,
    schema: str,
    generated_at: str,
    kind: str,
    filename: str,
    sha256: str,
    size_bytes: int | None,
    media_type: str | None,
    native_path: str,
    subjects: list[dict[str, Any]],
    relations: list[dict[str, Any]] | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    card = {
        "schema": card_check.CARD_SCHEMA_ID,
        "card_id": "",
        "producer": {"tool": HUB_TOOL, "version": __version__, "schema": schema, "generated_at": generated_at},
        "source": {
            "kind": kind,
            "doc_id": "",
            "sha256": sha256,
            "filename": filename,
            "size_bytes": size_bytes,
            "media_type": media_type,
            "inputs": [],
        },
        "outputs": [{"role": "native", "path": native_path, "schema": schema}],
        "context": None,
        "subjects": [s for s in subjects if s["claims"]],
        "relations": relations or [],
        "warnings": [ADAPTER_WARNING] + list(warnings or []),
    }
    refs = {s["ref"] for s in card["subjects"]}
    card["relations"] = [r for r in card["relations"] if r["from"] in refs and r["to"] in refs]
    return card_check.finalize_card(card)


def is_adapter_card(card: dict[str, Any]) -> bool:
    return (card.get("producer") or {}).get("tool") == HUB_TOOL and any(
        str(w).startswith("hub-adapter:") for w in card.get("warnings") or []
    )


def converter_of(card: dict[str, Any]) -> str:
    """The converter whose data a card carries (the producer itself for converter cards)."""
    producer = card.get("producer") or {}
    if producer.get("tool") == HUB_TOOL:
        return SCHEMA_TO_CONVERTER.get(str(producer.get("schema")), HUB_TOOL)
    return str(producer.get("tool") or "unknown")


def status_value(raw: Any) -> str | None:
    """English status enum from a raw status ('Published', 'Shared S3', 'WIP')."""
    if raw is None or str(raw).strip() == "":
        return None
    return card_check.lookup("status", raw) or card_check.status_from_suitability(card_check.suitability_code(raw))


def adapter_cards(ws: Any) -> list[tuple[dict[str, Any], str]]:
    """Every adapter card for the workspace as (card, native output path relative to the workspace)."""
    from . import cde, ifc, outlook, pdf_markdown, validation, vectorpdf

    builders: list[Callable[[Any], list[tuple[dict[str, Any], str]]]] = [
        cde.build,
        ifc.build,
        vectorpdf.build,
        pdf_markdown.build,
        outlook.build,
        validation.build,
    ]
    out: list[tuple[dict[str, Any], str]] = []
    for build in builders:
        out.extend(build(ws))
    return out
