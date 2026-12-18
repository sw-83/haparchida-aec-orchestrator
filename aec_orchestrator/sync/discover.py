# SPDX-License-Identifier: Apache-2.0
"""Sync step 1 and 2: find and validate the cards, mark stale ones.

Cards come from two places:
* `*.card.json` files that converters write next to their outputs;
* the hub adapters, which build cards from native outputs that have no card.

A valid converter card replaces the adapter card for the same source (same
sha256 and the same converter). Invalid cards are kept in the list with their
errors and are not used.
"""

from __future__ import annotations

from typing import Any

from ..adapters import adapter_cards, converter_of, is_adapter_card, without_private_text
from ..contract import card_check
from ..monitor.collect import read_json

MAX_CARD_FILES = 5000
SKIP_DIRS = {"_orchestrator", ".git", "__pycache__", "node_modules", ".venv", "venv"}


def _card_files(ws: Any) -> list[Any]:
    roots = {ws.root}
    for key, default in (("cde", "cde_out"), ("ifc", "ifc_out"), ("vectorpdf", "vectorpdf_out"),
                         ("pdf_markdown", "pdf_markdown_out")):
        try:
            roots.add(ws.path(ws.output_rel(key, default)))
        except ValueError:
            continue
    found = []
    for root in sorted(roots):
        if not root.is_dir():
            continue
        pattern = "*.card.json" if root == ws.root else "**/*.card.json"
        for path in sorted(root.glob(pattern)):
            if any(part in SKIP_DIRS for part in path.relative_to(ws.root).parts[:-1]):
                continue
            if path not in found:
                found.append(path)
            if len(found) >= MAX_CARD_FILES:
                return found
    return found


def _output_exists(ws: Any, card_path: Any, rel: str) -> bool:
    """An output path may be relative to the card's folder or to the workspace."""
    for base in (card_path.parent, ws.root):
        try:
            target = (base / rel).resolve()
            target.relative_to(ws.root.resolve())
        except (OSError, ValueError):
            continue
        if target.exists():
            return True
    return False


def _entry(card: dict[str, Any], *, path: str | None, native: str | None, kind: str, errors: list[str]) -> dict[str, Any]:
    producer = card.get("producer") if isinstance(card.get("producer"), dict) else {}
    source = card.get("source") if isinstance(card.get("source"), dict) else {}
    return {
        "card_id": card.get("card_id"),
        "path": path,
        "native": native,
        "producer_kind": kind,
        "converter": converter_of(card),
        "producer": f"{producer.get('tool', '?')}@{producer.get('version', '?')}",
        "schema": producer.get("schema"),
        "generated_at": producer.get("generated_at"),
        "source": {"filename": source.get("filename"), "sha256": source.get("sha256")},
        "state": "invalid" if errors else "ok",
        "errors": errors[:20],
        "card": card,
    }


def discover(ws: Any) -> list[dict[str, Any]]:
    """All cards as entries, converter cards first, each with a state: ok, invalid, stale, replaced or duplicate."""
    entries: list[dict[str, Any]] = []
    for path in _card_files(ws):
        data = read_json(path, (card_check.CARD_SCHEMA_ID,))
        rel = ws.rel(path)
        if not isinstance(data, dict):
            entries.append({"card_id": None, "path": rel, "native": None, "producer_kind": "converter",
                            "converter": "unknown", "producer": "?", "schema": None, "generated_at": None,
                            "source": {}, "state": "invalid", "errors": ["not a JSON object"], "card": None})
            continue
        errors = card_check.validate_card(data)
        if errors and all(e.endswith(" are not allowed in cards") for e in errors):      # e-mail addresses, absolute paths
            data = without_private_text(data)
            errors = card_check.validate_card(data)
        kind = "hub-adapter" if is_adapter_card(data) else "converter"
        entry = _entry(data, path=rel, native=None, kind=kind, errors=errors)
        if not errors:
            missing = [o["path"] for o in data["outputs"] if not _output_exists(ws, path, o["path"])]
            if missing:
                entry["state"] = "stale"
                entry["errors"] = [f"output missing: {m}" for m in missing[:5]]
        entries.append(entry)

    covered = {
        (e["converter"], e["source"].get("sha256"))
        for e in entries
        if e["state"] == "ok" and e["producer_kind"] == "converter"
    }
    covered_outputs: set[tuple[str, str]] = set()
    for e in entries:
        if e["state"] != "ok" or e["producer_kind"] != "converter" or not e.get("path"):
            continue
        card_parent = ws.path(e["path"]).parent
        for out_item in (e.get("card") or {}).get("outputs") or []:
            rel_out = out_item.get("path")
            if not rel_out:
                continue
            for base in (card_parent, ws.root):
                try:
                    target = (base / rel_out).resolve()
                    rel_ws = target.relative_to(ws.root.resolve()).as_posix()
                except (OSError, ValueError):
                    continue
                if target.exists():
                    covered_outputs.add((e["converter"], rel_ws))
                    break
    for card, native in adapter_cards(ws):
        errors = card_check.validate_card(card)
        entry = _entry(card, path=None, native=native, kind="hub-adapter", errors=errors)
        if not errors and (
            (entry["converter"], entry["source"].get("sha256")) in covered
            or (entry["converter"], native) in covered_outputs
        ):
            entry["state"] = "replaced"
        entries.append(entry)
    _mark_duplicates(entries)
    return entries


def _claim_count(entry: dict[str, Any]) -> int:
    return sum(len(s.get("claims") or []) for s in (entry.get("card") or {}).get("subjects") or [])


def _mark_duplicates(entries: list[dict[str, Any]]) -> None:
    """One card per source: copies of the same source (same card_id) are used once, the richest one.

    A copy under another file name that the CDE registers in another container is a twin file:
    `match.twin_links` links it under its own name and asks the user (`identical_files`).
    """
    groups: dict[str, list[dict[str, Any]]] = {}
    for e in entries:
        if e["state"] == "ok":
            groups.setdefault(str(e["card_id"]), []).append(e)
    for group in groups.values():
        if len(group) < 2:
            continue
        group.sort(key=lambda e: (-_claim_count(e), str(e.get("path") or e.get("native"))))
        kept = group[0].get("path") or group[0].get("native")
        for e in group[1:]:
            e["state"] = "duplicate"
            e["errors"] = [f"same source (sha256) as {kept}"]
            e["duplicate_of"] = kept


def usable(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [e for e in entries if e["state"] == "ok"]
