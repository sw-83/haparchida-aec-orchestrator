# SPDX-License-Identifier: Apache-2.0
"""Mail background for the user's questions and decisions (`outlook_markdown.context/1`, display only).

haparchida-outlook-markdown can write `raw/mail/mail_context.jsonl`: dated statements about drawings found in e-mails.
They are information for the person who decides, not claims:

* nothing here is a card, and `sync` never reads this file, so registry, events and questions stay as they are;
* a statement is only ever shown beside an existing question or a current decision about the same drawing and key;
* it never opens, answers or closes a question, and never changes a count.

A current decision gets `newer_mail` when the last mail about its drawing and key states another value and could not have
been known when the user decided. Where the order of two revisions is not certain, there is only background. The note goes away with the user's next answer. Nothing here writes to disk.
"""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..adapters import status_value
from ..agent_kit.hooks._common import detect_privacy_leaks
from ..contract import card_check

CONTEXT_SCHEMA = "outlook_markdown.context/1"
CONTEXT_FILE = "mail_context.jsonl"
MAX_BYTES = 16 * 1024 * 1024
MAX_SHOWN = 5
KEYS = ("revision", "status", "suitability")
# Roles are words from this list, so that no name can stand in their place. Anything else is shown as "other".
ROLES = frozenset({
    "client", "client representative", "project manager", "architect", "landscape architect", "interior architect", "structural engineer",
    "mep engineer", "electrical engineer", "fire engineer", "civil engineer", "building physics", "surveyor", "checking engineer",
    "authority", "consultant", "bim manager", "document control", "site manager", "contractor", "subcontractor", "supplier",
    "facility manager", "user", "appointing party", "lead appointed party", "appointed party", "other",
})
_STATUS = ("wip", "shared", "published", "archived")

_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_DAY = re.compile(r"(\d{4}-\d{2}-\d{2})?")
_ROLE = re.compile(r"[a-z0-9_ -]{0,40}")
_PATTERNS = {
    "id": re.compile(r"[0-9a-f]{8}-\d{1,4}"),
    "mail_id": re.compile(r"[0-9a-f]{8}"),
    "sent": re.compile(rf"({_TIME.pattern})?"),
    "imported": _TIME,
    "applies_from": _DAY,
    "from_role": _ROLE,
    "container": re.compile(r"[^\s/\\]{1,120}"),
    "revision": re.compile(r"([A-Za-z]{1,2}|[A-Za-z]{0,3}\d{1,4}([.-]\d{1,3})?)?"),
    "key": re.compile("|".join(KEYS)),
    "value": re.compile(r"[A-Za-z0-9.+-]{1,20}"),
    "read_by": re.compile("rule|ai"),
}
_SUITABILITY = re.compile(r"S[0-7]|A[1-9]\d?|B[1-9]\d?|CR")
_FIELDS = {"schema", "kind", "to_roles", "approver", *_PATTERNS}


@dataclass
class MailContext:
    statements: list[dict[str, Any]] = field(default_factory=list)
    last_mail: str = ""
    skipped: int = 0
    problem: str = ""


def _valid(row: dict[str, Any]) -> bool:
    """Only the known fields with the known shapes: no free text, so no names or mail text can slip in."""
    if set(row) != _FIELDS or not all(isinstance(row[k], str) and p.fullmatch(row[k]) for k, p in _PATTERNS.items()):
        return False
    if not all(row[k] == "" or _when(row[k]) for k in ("sent", "imported", "applies_from")):
        return False                                    # 31 February
    value = row["value"]
    if not (value in _STATUS if row["key"] == "status" else (_SUITABILITY if row["key"] == "suitability" else _PATTERNS["revision"]).fullmatch(value)):
        return False
    roles = row["to_roles"]
    if not isinstance(roles, list) or len(roles) > 20 or not all(isinstance(r, str) and _ROLE.fullmatch(r) for r in roles):
        return False
    return (row["approver"] is None or isinstance(row["approver"], bool)) and not detect_privacy_leaks(row["container"])


def _role(text: str) -> str:
    return text if text in ROLES or not text else "other"


def load(path: Path) -> MailContext:
    """Read the file; lines in another shape are skipped and counted, never guessed."""
    out = MailContext()
    try:
        if path.stat().st_size > MAX_BYTES:
            out.problem = "the file is too large and was not read"
            return out
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        out.problem = f"the file cannot be read ({type(exc).__name__})"
        return out
    newer = False
    for text in lines:
        if not text.strip():
            continue
        try:
            row = json.loads(text)
        except (ValueError, RecursionError):
            row = None
        schema = str(row.get("schema") or "") if isinstance(row, dict) else ""
        if schema == CONTEXT_SCHEMA and row.get("kind") == "statement" and _valid(row):
            row["from_role"], row["to_roles"] = _role(row["from_role"]), list(dict.fromkeys(_role(r) for r in row["to_roles"] if r))
            out.statements.append(row)
        elif schema == CONTEXT_SCHEMA and row.get("kind") == "summary":
            last = row.get("last_mail")
            out.last_mail = last if isinstance(last, str) and _TIME.fullmatch(last) else ""
        else:
            newer |= schema.startswith(CONTEXT_SCHEMA.rpartition("/")[0] + "/") and schema != CONTEXT_SCHEMA
            out.skipped += 1
    if newer:
        out.problem = "the file has a newer format than this version reads"
    elif out.skipped and not out.statements:
        out.problem = "the file holds no readable statement"
    return out


# --------------------------------------------------------------------------- matching


def _when(value: Any) -> datetime | None:
    """A time or a day as UTC; None when unreadable."""
    try:
        dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _norm(key: str, value: Any) -> str:
    """Comparable form: `Published (revision C)`, `freigegeben` and `published` are the same answer, and so are `P2` and `P02`."""
    text = str(value or "").partition(" (")[0].strip()
    if key == "status":
        return status_value(text) or text.casefold()
    if key == "suitability":
        return card_check.suitability_code(text) or text.casefold()
    text = re.sub(r"^(?:rev(?:ision)?|index)\b[\s._-]*", "", text.casefold())
    return re.sub(r"(?<!\d)0+(?=\d)", "", text)


def _target(question: dict[str, Any]) -> tuple[str, str]:
    """(container ID, revision) a question is about; ('', '') when it is about something else."""
    for name in (question.get("source"), question.get("subject")):
        kind, sep, rest = str(name or "").partition(":")
        if sep and kind == "container":
            return rest, ""
        if sep and kind == "revision":
            cid, _, rev = rest.rpartition("/")
            return cid, rev
    return str(question.get("subject") or ""), ""


class _Register:
    """What the registry knows about a drawing: its current revision, all revisions, and the date of an entry."""

    def __init__(self, registry: dict[str, Any] | None):
        self.entities = {str(e.get("key")): e.get("resolved") or {} for e in (registry or {}).get("entities") or [] if isinstance(e, dict)}
        self.dates: dict[tuple[str, str], datetime | None] = {}
        for name in self.entities:
            kind, _, rest = name.partition(":")
            cid, sep, rev = rest.rpartition("/")
            if kind == "revision" and sep:
                value = self._value(name, "uploaded_at")
                self.dates[cid.casefold(), _norm("revision", rev)] = _when(value) if value else None

    def _value(self, entity: str, key: str) -> Any:
        found = self.entities.get(entity, {}).get(key)
        return found.get("value") if isinstance(found, dict) else None

    def current(self, cid: str) -> str:
        return str(self._value(f"container:{cid}", "revision") or "")

    def _date(self, cid: str, rev: str) -> datetime | None:
        """The upload date of a revision, whatever its spelling."""
        return self.dates.get((cid.casefold(), _norm("revision", rev)))

    def order(self, cid: str, a: str, b: str) -> int | None:
        """-1, 0 or 1 when revision `a` is older than, the same as or newer than `b`; None when that is not certain.

        The dates in the register decide, else the number or the letter; a P and a C series are only comparable by date."""
        na, nb = _norm("revision", a), _norm("revision", b)
        if not na or not nb:
            return None
        if na == nb:
            return 0
        da, db = self._date(cid, a), self._date(cid, b)
        if da and db and da != db:
            return -1 if da < db else 1
        ma, mb = re.fullmatch(r"([a-z]*)([\d.-]*)", na), re.fullmatch(r"([a-z]*)([\d.-]*)", nb)
        if not ma or not mb or bool(ma[2]) != bool(mb[2]) or (ma[2] and ma[1] != mb[1]):
            return None
        if ma[2]:
            xa, xb = ([int(n) for n in re.findall(r"\d+", m[2])] for m in (ma, mb))
        else:
            xa, xb = (len(na), na), (len(nb), nb)       # A ... Z, AA, AB
        return None if xa == xb else -1 if xa < xb else 1

    def entered(self, cid: str, rev: str) -> datetime | None:
        return self._date(cid, rev or self.current(cid))


def _shown(row: dict[str, Any], now: datetime) -> dict[str, Any]:
    keep = ("mail_id", "sent", "from_role", "to_roles", "revision", "key", "value", "applies_from", "approver", "read_by")
    start = _when(row["applies_from"]) if row["applies_from"] else None
    return {**{k: row[k] for k in keep}, "announced": bool(start and start > now)}


def _since(row: dict[str, Any]) -> datetime:
    """When a statement starts to count: when the mail was sent, or the later day from which it applies."""
    times = [_when(row[k]) for k in ("sent", "applies_from") if row[k]]
    return max(times)


def _value_option(value: str) -> str:
    return f"--value={shlex.quote(value)}" if value.startswith("-") else f"--value {shlex.quote(value)}"


def _newer_mail(
    question: dict[str, Any], decision: dict[str, Any], rows: list[dict[str, Any]], cid: str, rev: str, register: _Register, now: datetime,
) -> dict[str, Any] | None:
    decided, key = _when(decision.get("at")), question["key"]
    if decided is None or decision.get("dismissed") or decision.get("value") is None:
        return None
    asked = rev or (_norm(key, decision["value"]) if key == "revision" else register.current(cid))

    def counts(row: dict[str, Any]) -> bool:
        """About the revision in question or a newer one, from somebody who may say so, and in force."""
        named = row["value"] if key == "revision" else row["revision"]
        return (row["approver"] is not False and (not named or register.order(cid, named, asked) in (0, 1))
                and bool(row["sent"]) and _since(row) <= now)
    current = [r for r in rows if counts(r)]
    if not current:
        return None
    newest = max(map(_since, current))                  # only the last word of the mails counts
    last = next((r for r in current if _since(r) == newest and _norm(key, r["value"]) != _norm(key, decision["value"])), None)
    if last is None:
        return None
    sent, imported, entered = _when(last["sent"]), _when(last["imported"]), register.entered(cid, rev)
    if entered is not None and newest < entered:
        return None                                     # the register's entry is younger than the mail
    if sent > decided:
        reason = "newer"
    elif newest > decided:
        reason = "applies_now"                          # announced before the decision, in force since then
    elif entered is not None and decided < imported <= now:
        reason = "imported_later"
    else:
        return None
    mail = last["mail_id"]
    command = (f"haparchida-aec-orchestrator decide --project . {question['id']} {_value_option(str(decision['value']))} "
               f"--evidence-ref mail:{mail} --note 'checked mail {mail}'")
    return {"reason": reason, "statement": _shown(last, now), "command": command}


def attach(
    path: Path, registry: dict[str, Any] | None, questions: list[dict[str, Any]], decisions: list[dict[str, Any]], now: str,
) -> dict[str, Any]:
    """Add `mail_background` to questions and `newer_mail` to current decisions, in place. Returns the summary for the snapshot."""
    if not path.is_file():
        return {"present": False}
    found, today = load(path), _when(now) or datetime.now(timezone.utc)
    by_drawing: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in sorted(found.statements, key=lambda r: (r["sent"], r["mail_id"], int(r["id"].rpartition("-")[2])), reverse=True):
        by_drawing.setdefault((row["container"].casefold(), row["key"]), []).append(row)
    register, newer = _Register(registry), 0
    current = {d.get("question_id"): d for d in decisions if d.get("status") == "current"}
    for q in questions:
        cid, rev = _target(q)
        rows = [r for r in by_drawing.get((cid.casefold(), str(q["key"])), [])
                if r["key"] == "revision" or register.order(cid, r["revision"], rev or register.current(cid)) != -1]
        if not rows:
            continue
        q["mail_background"] = {"statements": [_shown(r, today) for r in rows[:MAX_SHOWN]], "more": max(0, len(rows) - MAX_SHOWN)}
        decision = current.get(q["id"])
        hint = _newer_mail(q, decision, rows, cid, rev, register, today) if decision else None
        if hint:
            q["newer_mail"] = decision["newer_mail"] = hint
            newer += 1
    return {"present": True, "statements": len(found.statements), "skipped": found.skipped, "last_mail": found.last_mail,
            "decisions_with_newer_mail": newer, "problem": found.problem}


# --------------------------------------------------------------------------- text output


def statement_text(row: dict[str, Any]) -> str:
    """One statement on one line, for the command line."""
    who = (row["from_role"] or "role not set") + " -> " + (", ".join(filter(None, row["to_roles"])) or "role not set")
    notes = [f"revision {row['revision']}"] if row["revision"] and row["key"] != "revision" else []
    if row["applies_from"]:
        notes.append(("announced, applies from " if row["announced"] else "applies from ") + row["applies_from"])
    if row["approver"] is False:
        notes.append("sender is not an approving party")
    if row["read_by"] == "ai":
        notes.append("AI reading, check the mail")
    return (f"{row['sent'][:10] or 'no date'}  mail {row['mail_id']}  {who}  {row['key']} = {row['value']}"
            + (f"  [{'; '.join(notes)}]" if notes else ""))
