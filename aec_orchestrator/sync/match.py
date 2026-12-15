# SPDX-License-Identifier: Apache-2.0
"""Sync step 3: link artifacts (non-CDE cards) to CDE containers.

The first tier with exactly one candidate wins. More than one candidate in a
tier opens an `ambiguous_match` question and stops the search.

| Tier | Rule | Confidence |
|---|---|---|
| T1 | source sha256 equals a CDE revision's artifact.sha256 | exact |
| T2 | container ID and revision equal | high |
| T3 | container ID only | high |
| T4 | exact file name equals a revision's artifact.filename | high |
| T5 | file-name stem without the revision suffix equals a container ID | medium |
| T6 | ISO 19650 project and number equal, other fields differ | question only |

When T2, T4 or T5 links a file to a revision whose recorded sha256 differs, a
`changed_content` question asks whether it is the same document.

Identical files (same sha256): the same file name twice is one source, kept once. Under
another file name that the CDE registers in another container it is a twin file: it is
linked under its own name (`twin_of`) and an `identical_files` question asks whether both
containers hold the same document or only one file should be used.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from ..contract import card_check
from .claims import best_value, subject_records, subjects_of

CDE_CONVERTER = "haparchida-cde-json"


def containers_from(entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Container index from CDE cards: key -> {container_id, revisions{rev: {sha256, filename}}, current_revision}."""
    index: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if entry["converter"] != CDE_CONVERTER:
            continue
        for subject in subjects_of(entry, "container"):
            recs = subject_records(entry, subject)
            cid = best_value(recs, "container_id")
            if not cid:
                continue
            key = card_check.container_key(cid)
            item = index.setdefault(key, {"container_id": key, "revisions": {}, "current_revision": None, "cards": []})
            item["current_revision"] = item["current_revision"] or best_value(recs, "revision")
            item["cards"].append(entry["card_id"])
        refs = {r["from"]: r["to"] for r in entry["card"].get("relations") or [] if r.get("rel") == "revision_of"}
        for subject in subjects_of(entry, "revision"):
            cref = refs.get(subject["ref"])
            if not cref or not cref.startswith("container:"):
                continue
            key = card_check.container_key(cref.split(":", 1)[1])
            recs = subject_records(entry, subject)
            rev = best_value(recs, "revision")
            if key in index and rev:
                index[key]["revisions"][str(rev).upper()] = {
                    "sha256": best_value(recs, "artifact.sha256"),
                    "filename": best_value(recs, "artifact.filename"),
                }
    return index


def _artifact_subjects(entry: dict[str, Any]) -> list[dict[str, Any]]:
    subjects = subjects_of(entry, "container")
    doc = [s for s in subjects if s["ref"] == "doc"]
    return doc or subjects


def link_artifacts(entries: list[dict[str, Any]], containers: dict[str, dict[str, Any]]) -> dict[str, Any]:
    by_sha: dict[str, list[tuple[str, str]]] = defaultdict(list)
    by_name: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for key, c in containers.items():
        for rev, art in c["revisions"].items():
            if art.get("sha256"):
                by_sha[art["sha256"]].append((key, rev))
            if art.get("filename"):
                by_name[str(art["filename"]).lower()].append((key, rev))

    links: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []
    for entry in entries:
        if entry["converter"] in {CDE_CONVERTER, "haparchida-validation-report"}:
            continue
        card = entry["card"]
        sha, filename = card["source"]["sha256"], card["source"]["filename"]
        has_real_sha = not any("source sha256 missing" in str(w) for w in card.get("warnings") or [])
        # A card without a container subject can still match by its hash (T1) or file name (T4, T5).
        subjects = _artifact_subjects(entry) or [{"ref": "doc", "type": "container", "claims": []}]
        for subject in subjects:
            recs = subject_records(entry, subject)
            cid = card_check.container_key(best_value(recs, "container_id") or "")
            rev = str(best_value(recs, "revision") or "").upper() or None
            att_name = best_value(recs, "x.outlook.attachment_filename")
            is_doc = subject["ref"] == "doc"
            tiers: list[tuple[str, str, list[tuple[str, str | None]]]] = []
            if is_doc and has_real_sha:
                tiers.append(("T1", "exact", sorted(set(by_sha.get(sha, [])))))
            if cid and rev:
                tiers.append(("T2", "high", [(cid, rev)] if rev in containers.get(cid, {}).get("revisions", {}) else []))
            if cid:
                tiers.append(("T3", "high", [(cid, None)] if cid in containers else []))
            if att_name:
                tiers.append(("T4", "high", sorted(set(by_name.get(str(att_name).lower(), [])))))
            if is_doc:
                tiers.append(("T4", "high", sorted(set(by_name.get(str(filename).lower(), [])))))
                stem, stem_rev = card_check.container_from_filename(filename)
                stem = card_check.container_key(stem)
                tiers.append(("T5", "medium", [(stem, stem_rev)] if stem in containers and stem != cid else []))
            chosen = None
            for tier, confidence, cands in tiers:
                targets = sorted({c for c, _r in cands})
                if tier == "T1" and len(targets) > 1:
                    # Same content in several containers: the one that also has this file name wins.
                    named = [(c, r) for c, r in cands
                             if str(containers[c]["revisions"].get(r, {}).get("filename") or "").lower() == str(filename).lower()]
                    if len({c for c, _r in named}) == 1:
                        cands, targets = named, [named[0][0]]
                if len(targets) > 1:
                    issues.append({"kind": "ambiguous_match", "card_id": entry["card_id"], "tool": entry["converter"],
                                   "filename": filename, "subject_ref": subject["ref"], "tier": tier,
                                   "candidates": targets})
                    chosen = "ambiguous"
                    break
                if len(targets) == 1:
                    target = targets[0]
                    revs = sorted({r for c, r in cands if c == target and r})
                    link_rev = revs[0] if len(revs) == 1 else rev
                    chosen = {"card_id": entry["card_id"], "tool": entry["converter"], "filename": filename,
                              "subject_ref": subject["ref"], "container": f"container:{target}",
                              "revision": link_rev, "tier": tier, "confidence": confidence}
                    # Same container and revision (or file name) but other content than the CDE recorded.
                    known = containers[target]["revisions"].get(str(link_rev or ""), {}).get("sha256")
                    if is_doc and tier in {"T2", "T4", "T5"} and known and known != sha:
                        issues.append({"kind": "changed_content", "card_id": entry["card_id"], "tool": entry["converter"],
                                       "filename": filename, "subject_ref": subject["ref"],
                                       "container": f"container:{target}", "revision": link_rev,
                                       "known_sha256": known, "sha256": sha})
                    break
            if isinstance(chosen, dict):
                links.append(chosen)
                continue
            if chosen is None:
                partial = _partial_iso(cid, containers)
                if partial:
                    issues.append({"kind": "possible_match", "card_id": entry["card_id"], "tool": entry["converter"],
                                   "filename": filename, "subject_ref": subject["ref"], "tier": "T6",
                                   "candidates": partial, "container_id": cid})
                unmatched.append({"card_id": entry["card_id"], "tool": entry["converter"], "filename": filename,
                                  "reason": "no container found" if cid else "no container ID"})
    linked = {link["container"] for link in links}
    unmatched_containers = sorted(f"container:{k}" for k in containers if f"container:{k}" not in linked)
    return {"links": links, "issues": issues, "unmatched_artifacts": unmatched, "unmatched_containers": unmatched_containers}


def twin_links(
    entries: list[dict[str, Any]], containers: dict[str, dict[str, Any]], links: list[dict[str, Any]]
) -> dict[str, Any]:
    """Links and `identical_files` issues for twin files. Marks the twin entries `twin`."""
    by_name: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for key, c in containers.items():
        for rev, art in c["revisions"].items():
            if art.get("filename"):
                by_name[str(art["filename"]).lower()].append((key, rev))
    kept_by_card = {e["card_id"]: e for e in entries if e["state"] == "ok"}
    linked: dict[str, set[str]] = defaultdict(set)
    for lk in links:
        linked[lk["card_id"]].add(lk["container"].split(":", 1)[1])

    out_links: list[dict[str, Any]] = []
    groups: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for e in entries:
        kept = kept_by_card.get(e["card_id"])
        if e["state"] != "duplicate" or kept is None or e["converter"] == CDE_CONVERTER:
            continue
        name, kept_name = e["card"]["source"]["filename"], kept["card"]["source"]["filename"]
        if str(name).lower() == str(kept_name).lower():
            continue  # the same file twice: one source, kept once
        cands = sorted(set(by_name.get(str(name).lower(), [])))
        targets = sorted({c for c, _r in cands} - linked[e["card_id"]])
        if len(targets) != 1:
            continue
        target = targets[0]
        revs = sorted({r for c, r in cands if c == target})
        e["state"] = "twin"
        e["errors"] = [f"same content as {e.get('duplicate_of')}; linked under its own name"]
        out_links.append({"card_id": e["card_id"], "tool": e["converter"], "filename": name, "subject_ref": "doc",
                          "container": f"container:{target}", "revision": revs[0] if len(revs) == 1 else None,
                          "tier": "T4", "confidence": "high", "twin_of": kept_name})
        linked[e["card_id"]].add(target)
        groups[e["card_id"]].append((name, target))

    issues = []
    for card_id, twins in sorted(groups.items()):
        kept = kept_by_card[card_id]
        kept_name = kept["card"]["source"]["filename"]
        files = sorted([(kept_name, c) for c in sorted(linked[card_id]) if (c not in {t for _n, t in twins})] + twins)
        issues.append({"kind": "identical_files", "card_id": card_id, "tool": kept["converter"], "filename": kept_name,
                       "subject_ref": "doc", "files": files, "sha256": kept["card"]["source"]["sha256"]})
    return {"links": out_links, "issues": issues}


def _partial_iso(cid: str, containers: dict[str, dict[str, Any]]) -> list[str]:
    iso = card_check.parse_iso19650(cid)
    if not iso:
        return []
    out = []
    for key in containers:
        other = card_check.parse_iso19650(key)
        if other and other["project"] == iso["project"] and other["number"] == iso["number"] and key != cid:
            out.append(key)
    return sorted(out)
