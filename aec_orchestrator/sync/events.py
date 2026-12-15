# SPDX-License-Identifier: Apache-2.0
"""`_orchestrator/events.jsonl` (`haparchida.event/1`): append-only, idempotent.

Each event ID is a hash of what happened (type, subtype, entity, key, refs), never
of the time, so a second `sync` on unchanged inputs appends nothing (RULES 8).
"""

from __future__ import annotations

import json
from typing import Any

from .. import __version__
from ..adapters import HUB_TOOL
from ..contract import card_check
from ..monitor.collect import read_jsonl

EVENT_SCHEMA = "haparchida.event/1"
EVENTS_FILE = "events.jsonl"


def events_path(ws: Any):
    return ws.orchestrator_dir / EVENTS_FILE


def _event(type_: str, subtype: str, *, at: str, sync_id: str, entity: str | None, key: str | None,
           summary: str, refs: list[str], actor: str = "rule:sync", supersedes: str | None = None) -> dict[str, Any]:
    return {
        "schema": EVENT_SCHEMA,
        "event_id": "ev_" + card_check.stable_hash(type_, subtype, entity or "", key or "", sorted(refs)),
        "type": type_,
        "subtype": subtype,
        "at": at,
        "actor": actor,
        "producer": f"{HUB_TOOL}@{__version__}",
        "sync_id": sync_id,
        "entity": entity,
        "key": key,
        "summary": summary,
        "refs": sorted(refs),
        "supersedes": supersedes,
    }


def derive_events(registry: dict[str, Any], previous: dict[str, Any] | None) -> list[dict[str, Any]]:
    at = registry["generated_at"]
    sync_id = "sync_" + card_check.stable_hash(json.dumps(registry, sort_keys=True))
    out: list[dict[str, Any]] = []
    for card in registry["cards"]:
        ref = str(card["card_id"] or card.get("path"))
        where = card.get("path") or card.get("native")
        if card["state"] == "ok":
            out.append(_event("task", "card_added", at=at, sync_id=sync_id, entity=None, key=None, refs=[ref],
                              summary=f"{card['producer_kind']} card for {card['source'].get('filename')} ({where})"))
        elif card["state"] in {"invalid", "stale"}:
            out.append(_event("incident", f"card_{card['state']}", at=at, sync_id=sync_id, entity=None, key=None, refs=[ref],
                              summary=f"{where}: {'; '.join(card['errors'][:2])}"))
    if previous:
        now = {c["card_id"] for c in registry["cards"] if c["state"] == "ok"}
        for card in previous.get("cards") or []:
            if card.get("state") == "ok" and card.get("card_id") not in now:
                out.append(_event("task", "card_removed", at=at, sync_id=sync_id, entity=None, key=None,
                                  refs=[str(card["card_id"]), at],
                                  summary=f"card for {card.get('source', {}).get('filename')} is gone"))
    for ent in registry["entities"]:
        for link in ent.get("links") or []:
            if link.get("to"):
                rel = str(link.get("rel") or "linked")
                refs = [link["card_id"], link["subject_ref"], link["tier"], rel, str(link["to"])]
                summary = f"{ent['key']} {rel} {link['to']} ({link['filename']})"
            else:
                refs = [link["card_id"], link["subject_ref"], link["tier"]]
                summary = f"{link['filename']} linked to {ent['key']} ({link['tier']}, {link['confidence']})"
            out.append(_event("task", "linked", at=at, sync_id=sync_id, entity=ent["key"], key=None,
                              refs=refs, summary=summary))
        for key, res in ent["resolved"].items():
            if res["state"] == "decided":
                out.append(_event("decision", "decision_applied", at=at, sync_id=sync_id, entity=ent["key"], key=key,
                                  refs=[res["question_id"], str(res.get("decision_id"))], actor="user",
                                  summary=f"{ent['key']} {key} = {res['value']} (your decision)"))
    for q in registry["open_questions"]:
        out.append(_event("incident", "question_opened", at=at, sync_id=sync_id, entity=q.get("subject"), key=q.get("key"),
                          refs=[q["id"]], summary=f"{q['id']}: {q['title']}"))
    return out


def append_events(ws: Any, events: list[dict[str, Any]]) -> int:
    path = events_path(ws)
    known = {e.get("event_id") for e in read_jsonl(path, limit=10**7)} if path.is_file() else set()
    new = []
    for event in events:
        if event["event_id"] in known:
            continue
        known.add(event["event_id"])
        new.append(event)
    if new:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            for event in new:
                fh.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
    return len(new)
