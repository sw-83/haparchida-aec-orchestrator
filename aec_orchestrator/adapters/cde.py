# SPDX-License-Identifier: Apache-2.0
"""cde-json adapter: one bundle card per `*.cde.json` (containers and their revisions)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..contract import card_check
from ..monitor.collect import read_json
from ..project_profile import load_project_profile
from . import claim, file_time, make_card, pointer, status_value, utc_z

SCHEMA = "cde.project/1"
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_LEVEL_RE = re.compile(card_check.vocab()["level_code"]["pattern"])
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_ABS_PATH_RE = re.compile(r"^(?:/(?:Users|home|root|var|tmp|private|Volumes|mnt|opt|etc)/|[A-Za-z]:[\\/]|\\\\)")


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _safe_str(value: str) -> bool:
    return bool(value) and not _EMAIL_RE.search(value) and not _ABS_PATH_RE.match(value)


def _safe_raw(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    cleaned = _EMAIL_RE.sub("[redacted-email]", value)
    if _ABS_PATH_RE.match(cleaned):
        return Path(cleaned.replace("\\", "/")).name
    return cleaned


def _container_claims(
    c: dict[str, Any],
    i: int,
    *,
    role_table: str = "generic",
    role_overrides: dict | None = None,
    custom_regex: str | None = None,
) -> list[dict[str, Any]]:
    cid = _text(c.get("container_id"))
    out: list[dict[str, Any]] = []

    def add(key: str, value: Any, raw: Any, field: str, confidence: str = "high", origin: str = "observed") -> None:
        if value is None or value == "":
            return
        if isinstance(value, str) and not _safe_str(value):
            return
        out.append(
            claim(
                key,
                value,
                _safe_raw(raw),
                method=f"adapter.cde:containers.{field}",
                evidence=pointer("containers", i, field),
                confidence=confidence,
                origin=origin,
            )
        )

    add("container_id", cid, c.get("container_id"), "container_id", "exact")
    iso = card_check.parse_iso19650(cid, custom_regex=custom_regex)
    for field, value in (iso or {}).items():
        if f"iso19650.{field}" in card_check.vocab()["claim_keys"]:
            add(f"iso19650.{field}", value, cid, "container_id", "exact", "derived")
    add("title", _text(c.get("title")), c.get("title"), "title")
    add("revision", _text(c.get("current_revision")), c.get("current_revision"), "current_revision")
    add("status", status_value(c.get("current_status")), c.get("current_status"), "current_status")
    add("suitability", card_check.suitability_code(c.get("current_suitability")), c.get("current_suitability"), "current_suitability")
    add("phase", _text(c.get("current_phase")), c.get("current_phase"), "current_phase")
    discipline = card_check.lookup("discipline", c.get("discipline"))
    if discipline:
        add("discipline", discipline, c.get("discipline"), "discipline")
    elif iso and iso.get("role"):
        add("discipline", card_check.discipline_from_role(iso["role"], table=role_table, overrides=role_overrides),
            iso["role"], "container_id", "medium", "derived")
    doc_type = card_check.lookup("document_type", c.get("document_type"))
    if doc_type:
        add("document_type", doc_type, c.get("document_type"), "document_type")
    elif iso and iso.get("type"):
        add("document_type", card_check.document_type_from_iso_type(iso["type"]), iso["type"], "container_id", "medium", "derived")
    level = _text(c.get("level")).upper()
    if level and _LEVEL_RE.fullmatch(level) and level not in {"XX", "ZZ"}:
        add("level_code", level, c.get("level"), "level", "medium", "derived")
    return out


def _revision_claims(
    r: dict[str, Any],
    i: int,
    j: int,
    *,
    originator_org: str = "",
    provenance_salt: str | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(
        key: str,
        value: Any,
        raw: Any,
        field: str,
        confidence: str = "high",
        qualifiers: dict | None = None,
        origin: str = "observed",
    ) -> None:
        if value is None or value == "":
            return
        if isinstance(value, str) and not _safe_str(value):
            return
        out.append(
            claim(
                key,
                value,
                _safe_raw(raw),
                method=f"adapter.cde:revisions.{field}",
                evidence=pointer("containers", i, "revisions", j, field),
                confidence=confidence,
                origin=origin,
                qualifiers=qualifiers,
            )
        )

    add("revision", _text(r.get("revision_id") or r.get("revision")), r.get("revision_id"), "revision_id")
    add("status", status_value(r.get("status") or r.get("raw_status")), r.get("raw_status") or r.get("status"), "status")
    add("suitability", card_check.suitability_code(r.get("suitability")), r.get("suitability"), "suitability")
    add("phase", _text(r.get("phase")), r.get("phase"), "phase")
    sha = _text(r.get("sha256")).lower()
    if _SHA_RE.match(sha):
        add("artifact.sha256", sha, r.get("sha256"), "sha256", "exact")
    name = Path(_text(r.get("filename")).replace("\\", "/")).name
    if name:
        add("artifact.filename", name, r.get("filename"), "filename")
    for key in ("uploaded_at", "approved_at"):
        value, qualifiers = card_check.normalize_timestamp(r.get(key))
        if value:
            if len(value) == 10:
                value = value + "T00:00:00"
                qualifiers = {**qualifiers, "tz": "unknown"}
            add(key, value, r.get(key), key, qualifiers=qualifiers)
    add("review_outcome", _text(r.get("review_outcome")), r.get("review_outcome"), "review_outcome", "medium")

    # Two-tier pseudonymized legal provenance (org code + contractual role + salted pseudonym hash; zero raw PII)
    org = _text(r.get("organization") or originator_org)
    if _safe_str(org):
        add("provenance.originator_org", org, org, "organization", "high", origin="derived")
    raw_approver = _text(r.get("approved_by"))
    raw_uploader = _text(r.get("uploaded_by"))
    explicit_role = _text(r.get("contractual_role")).lower()
    valid_roles = set(card_check.vocab()["contractual_role"]["enum"])
    if explicit_role in valid_roles:
        c_role = explicit_role
    elif raw_approver:
        c_role = "appointing_party"
    elif raw_uploader:
        c_role = "task_team"
    else:
        c_role = ""
    if c_role:
        add("provenance.contractual_role", c_role, c_role, "contractual_role", "medium", origin="derived")
        actor_raw = raw_approver or raw_uploader
        if actor_raw:
            # None without a project salt: add() then skips the claim and only the role is kept.
            ahash = card_check.pseudonymize_actor(actor_raw, contractual_role=c_role, salt=provenance_salt)
            add("provenance.actor_hash", ahash, "pseudonymized", "approved_by" if raw_approver else "uploaded_by", "high", origin="derived")
    return out


def build(ws: Any) -> list[tuple[dict[str, Any], str]]:
    folder = ws.path(ws.output_rel("cde", "cde_out"))
    if not folder.is_dir():
        return []
    profile = load_project_profile(getattr(ws, "root", None))
    role_table = str(profile.get("national_annex") or "generic")
    role_overrides = profile.get("role_overrides") if isinstance(profile.get("role_overrides"), dict) else None
    custom_regex = profile.get("container_id_regex")
    provenance_salt = str(profile.get("provenance_salt") or "")  # empty: cards keep the role, no actor hash
    cards = []
    for path in sorted(folder.glob("*.cde.json")):
        data = read_json(path, ("cde.project/",))
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            continue
        subjects, relations = [], []
        container_subjects: dict[str, dict[str, Any]] = {}
        container_refs: set[str] = set()
        for i, c in enumerate(data.get("containers") or []):
            if not isinstance(c, dict) or not _text(c.get("container_id")):
                continue
            cid_key = card_check.container_key(c["container_id"])
            if not _safe_str(cid_key):
                continue
            cref = f"container:{cid_key}"
            container_refs.add(cref)
            iso = card_check.parse_iso19650(cid_key, custom_regex=custom_regex) or {}
            c_claims = _container_claims(
                c, i, role_table=role_table, role_overrides=role_overrides, custom_regex=custom_regex
            )
            if cref in container_subjects:
                container_subjects[cref]["claims"].extend(c_claims)
            else:
                c_subj = {"ref": cref, "type": "container", "claims": c_claims}
                container_subjects[cref] = c_subj
                subjects.append(c_subj)
            rev_subjects: dict[str, dict[str, Any]] = {}
            for j, r in enumerate(c.get("revisions") or []):
                if not isinstance(r, dict):
                    continue
                rev = _text(r.get("revision_id") or r.get("revision"))
                if not rev:
                    continue
                rref = f"revision:{cid_key}/{rev}"
                claims = _revision_claims(
                    r, i, j, originator_org=str(iso.get("originator") or ""), provenance_salt=provenance_salt
                )
                if rref in rev_subjects:
                    rev_subjects[rref]["claims"].extend(claims)
                else:
                    subj = {"ref": rref, "type": "revision", "claims": claims}
                    rev_subjects[rref] = subj
                    subjects.append(subj)
                    relations.append({"from": rref, "rel": "revision_of", "to": cref})
        # First-class BCF issue subjects (PII-free)
        seen_issues: dict[str, dict[str, Any]] = {}
        for k, issue in enumerate(data.get("bcf_issues") or []):
            if not isinstance(issue, dict) or not _safe_str(_text(issue.get("topic_guid"))):
                continue
            guid = _text(issue["topic_guid"])
            iref = f"issue:{guid}"
            iclaims = [
                claim("issue.guid", guid, guid, method="adapter.cde:bcf.topic_guid",
                      evidence=pointer("bcf_issues", k, "topic_guid"), confidence="exact")
            ]
            istatus = _text(issue.get("status"))
            if _safe_str(istatus):
                iclaims.append(claim("issue.status", istatus, _safe_raw(issue.get("status")),
                                     method="adapter.cde:bcf.status", evidence=pointer("bcf_issues", k, "status"), confidence="high"))
            iprio = _text(issue.get("priority"))
            if _safe_str(iprio):
                iclaims.append(claim("issue.priority", iprio, _safe_raw(issue.get("priority")),
                                     method="adapter.cde:bcf.priority", evidence=pointer("bcf_issues", k, "priority"), confidence="high"))
            assigned = _text(issue.get("assigned_to"))
            if assigned:
                iclaims.append(claim("issue.assigned_role", "task_team", "assigned", method="adapter.cde:bcf.assigned_role",
                                     evidence=pointer("bcf_issues", k, "assigned_to"), confidence="medium", origin="derived"))
                ahash = card_check.pseudonymize_actor(assigned, contractual_role="task_team", salt=provenance_salt)
                if ahash:
                    iclaims.append(claim("provenance.actor_hash", ahash,
                                         "pseudonymized", method="adapter.cde:bcf.assigned_to",
                                         evidence=pointer("bcf_issues", k, "assigned_to"), confidence="high", origin="derived"))
            if iref in seen_issues:
                existing = {(c["key"], c["value"]) for c in seen_issues[iref]["claims"]}
                for c_item in iclaims:
                    if (c_item["key"], c_item["value"]) not in existing:
                        seen_issues[iref]["claims"].append(c_item)
            else:
                subj = {"ref": iref, "type": "issue", "claims": iclaims}
                seen_issues[iref] = subj
                subjects.append(subj)
            for lcid in issue.get("linked_container_ids") or []:
                lcref = f"container:{card_check.container_key(lcid)}"
                if lcref in container_refs:
                    relations.append({"from": iref, "rel": "affects", "to": lcref})
        stat = path.stat()
        cards.append(
            (
                make_card(
                    schema=SCHEMA,
                    generated_at=utc_z(data.get("generated_at")) or file_time(path),
                    kind="bundle",
                    filename=path.name,
                    sha256=card_check.sha256_file(path),
                    size_bytes=stat.st_size,
                    media_type="application/json",
                    native_path=ws.rel(path),
                    subjects=subjects,
                    relations=relations,
                ),
                ws.rel(path),
            )
        )
    return cards
