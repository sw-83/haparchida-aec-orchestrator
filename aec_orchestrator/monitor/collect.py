# SPDX-License-Identifier: Apache-2.0
"""Read-only collectors: one per converter, working on the files each converter already writes.

Every collector returns a plain dict ("tile") with:

- `present`, `output_dir`, `last_run`, `counts`, `warnings`, `charts`;
- `flags`: points the converter could not settle alone. `questions.py` turns
  them into open questions for the user.

Collectors never write. Paths in the output are relative to the workspace.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from ..agent_tools import load_default_settings

# Same large-file rule as cde-json's federation: above this size a JSON file is
# parsed only when its first bytes name the expected format.
JSON_FULL_PARSE_MAX_BYTES = 8 * 1024 * 1024
JSON_PEEK_BYTES = 4096
JSONL_MAX_LINES = 50_000
MAIL_FRONTMATTER_MAX_BYTES = 64 * 1024

SERIES_ORDER = (
    "cde-json",
    "ifc-json",
    "vectorpdf-json",
    "pdf-markdown",
    "outlook-markdown",
    "dms_ecm-json",
)

_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)
_YAML_LINE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.*)$")
_SIZE_SUFFIX_RE = re.compile(r"\s+\([^()]*\)\s*$")


# --------------------------------------------------------------------------- workspace


@dataclass
class Workspace:
    """A project workspace plus the settings that say where each converter writes."""

    root: Path
    settings: dict[str, Any] = field(default_factory=dict)
    settings_source: str = "defaults"
    settings_error: str | None = None  # why the project's settings file could not be used

    @classmethod
    def open(cls, root: Path | str) -> "Workspace":
        root_path = Path(root).resolve()
        if not root_path.is_dir():
            raise ValueError(f"project folder not found: {root}")
        settings_file = root_path / "_orchestrator" / "agent_settings.json"
        error = None
        if settings_file.is_file():
            try:
                data = json.loads(settings_file.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict) and isinstance(data.get("workspace_layout"), dict):
                    return cls(root_path, data, "_orchestrator/agent_settings.json")
                error = "agent_settings.json has no workspace_layout block"
            except (OSError, ValueError) as exc:
                error = f"agent_settings.json cannot be read: {type(exc).__name__}: {exc}".replace(str(root_path), ".")
        return cls(root_path, load_default_settings(), "defaults", error)

    @property
    def name(self) -> str:
        return self.root.name

    @property
    def orchestrator_dir(self) -> Path:
        """The hub's own folder (registry, events, decisions). Must stay inside the project."""
        rel = self.settings.get("workspace_layout", {}).get("orchestrator_dir", "_orchestrator")
        try:
            return resolve_inside(self.root, rel)
        except ValueError as exc:
            raise ValueError(
                f"workspace_layout.orchestrator_dir {rel!r} in {self.settings_source} is not allowed: {exc}"
            ) from exc

    def output_rel(self, key: str, default: str) -> str:
        outputs = self.settings.get("workspace_layout", {}).get("outputs")
        value = outputs.get(key, default) if isinstance(outputs, dict) else default
        return str(value) if isinstance(value, str) and value else default

    def path(self, rel: str) -> Path:
        """Resolve a workspace-relative path and refuse anything outside the workspace."""
        return resolve_inside(self.root, rel)

    def rel(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.root).as_posix()
        except ValueError:
            return path.name


def append_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    """Append rows to a JSONL log. A last line without a line break (an editor, a crash) is ended first,
    so the new row never joins it."""
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    torn = False
    if path.is_file() and path.stat().st_size:
        with path.open("rb") as fh:
            fh.seek(-1, 2)
            torn = fh.read(1) != b"\n"
    text = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(("\n" if torn else "") + text)


def resolve_inside(root: Path, rel: str) -> Path:
    """Return `root/rel` resolved; raise ValueError when it leaves `root`."""
    if not isinstance(rel, str) or not rel or "\x00" in rel:
        raise ValueError("empty or invalid path")
    candidate = Path(rel)
    if candidate.is_absolute() or re.match(r"^[A-Za-z]:[\\/]", rel):
        raise ValueError("absolute paths are not allowed; give a path inside the project")
    resolved = (root / candidate).resolve()
    if resolved != root and not resolved.is_relative_to(root):
        raise ValueError("path leaves the project folder")
    return resolved


# --------------------------------------------------------------------------- readers


def iso_mtime(path: Path) -> str | None:
    try:
        ts = path.stat().st_mtime
    except OSError:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def read_json(path: Path, markers: tuple[str, ...] = ()) -> Any:
    """Parse a JSON file; `None` on any error. Large files need a format marker in their head."""
    try:
        size = path.stat().st_size
        if size > JSON_FULL_PARSE_MAX_BYTES:
            if not markers:
                return None
            with path.open("rb") as fh:
                head = fh.read(JSON_PEEK_BYTES).decode("utf-8", errors="ignore")
            if not any(m in head for m in markers):
                return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def has_shape(data: Any, shape: Any) -> bool:
    """Are the parts the hub reads of the expected type? A file edited by hand can be valid JSON and still be unusable.

    `shape`: a dict names the keys to look at, `[shape]` is a list of such values, a type is that type. Missing and null are fine."""
    if data is None:
        return True
    if isinstance(shape, dict):
        return isinstance(data, dict) and all(has_shape(data.get(key), part) for key, part in shape.items())
    if isinstance(shape, list):
        return isinstance(data, list) and all(has_shape(item, shape[0]) for item in data)
    return isinstance(data, shape)


CDE_SHAPE = {"containers": [{"revisions": list}], "semantic_links": list, "events": list, "discrepancies": list}
IFC_SHAPE = {"source": {}, "audit": {"duplicate_property_sets": {}}}
DRAWING_SHAPE = {"quality_audit": {"confidence_scores": {}}, "pages": [{"plankopf": {"fields": {}}}],
                 "observed_metadata": {"filename_candidates": {"revision_candidates": list}}}
RECORD_SHAPE = {"document": {}, "pages": list}


def read_jsonl(path: Path, limit: int = JSONL_MAX_LINES) -> Iterator[dict[str, Any]]:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                if i >= limit:
                    return
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict):
                    yield obj
    except OSError:
        return


def read_frontmatter(path: Path) -> dict[str, Any]:
    """Read the simple YAML front matter outlook-markdown writes (flat keys, JSON-style values)."""
    try:
        with path.open("rb") as fh:
            raw = fh.read(MAIL_FRONTMATTER_MAX_BYTES)
    except OSError:
        return {}
    text = raw.decode("utf-8-sig", errors="replace")
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return {}
    out: dict[str, Any] = {}
    current_list_key: str | None = None
    for raw_line in match.group(1).splitlines():
        stripped = raw_line.strip()
        if current_list_key and stripped.startswith("- "):
            item = stripped[2:].strip()
            try:
                val = json.loads(item)
            except json.JSONDecodeError:
                val = item.strip("'\"")
            out[current_list_key].append(val)
            continue
        m = _YAML_LINE_RE.match(stripped)
        if not m:
            current_list_key = None
            continue
        key, raw_value = m.group(1), m.group(2).strip()
        if not raw_value:
            out[key] = []
            current_list_key = key
            continue
        current_list_key = None
        try:
            out[key] = json.loads(raw_value)
        except json.JSONDecodeError:
            out[key] = raw_value.strip("'\"")
    return out


def iso_week(timestamp: str) -> str | None:
    try:
        dt = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    year, week, _ = dt.isocalendar()
    return f"{year}-W{week:02d}"


def _max_iso(values: list[str | None]) -> str | None:
    clean = [v for v in values if isinstance(v, str) and v]
    return max(clean) if clean else None


def _fill_periods(counter: Counter, kind: str, cap: int = 104) -> Counter:
    """Add zero counts for missing weeks (`YYYY-Www`) or months (`YYYY-MM`) between the first and last."""
    if len(counter) < 2:
        return counter
    keys = sorted(counter)
    filled = Counter(counter)
    try:
        if kind == "week":
            start = datetime.strptime(keys[0] + "-1", "%G-W%V-%u")
            end = datetime.strptime(keys[-1] + "-1", "%G-W%V-%u")
            step, n = 0, 0
            while n < cap:
                day = start.fromordinal(start.toordinal() + step)
                if day > end:
                    break
                y, w, _ = day.isocalendar()
                filled.setdefault(f"{y}-W{w:02d}", 0)
                step += 7
                n += 1
        else:
            y, m = map(int, keys[0].split("-"))
            ey, em = map(int, keys[-1].split("-"))
            n = 0
            while (y, m) <= (ey, em) and n < cap:
                filled.setdefault(f"{y}-{m:02d}", 0)
                m += 1
                if m > 12:
                    y, m = y + 1, 1
                n += 1
    except ValueError:
        return counter
    return filled


def _counter_rows(counter: Counter, *, sort_by_key: bool = False) -> list[dict[str, Any]]:
    items = sorted(counter.items()) if sort_by_key else sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    return [{"label": str(k), "value": int(v)} for k, v in items]


def _tile(tool: str, ws: Workspace, out_rel: str, *, role: str) -> dict[str, Any]:
    return {
        "tool": tool,
        "role": role,
        "output_dir": out_rel,
        "present": False,
        "state": "no_output",
        "last_run": None,
        "counts": {},
        "warnings": [],
        "charts": {},
        "flags": [],
        "files": [],
    }


def norm_time(value: str | None) -> str | None:
    """`…+00:00` → `…Z`; other values unchanged."""
    if isinstance(value, str) and value.endswith("+00:00"):
        return value[:-6] + "Z"
    return value


def _finish(tile: dict[str, Any]) -> dict[str, Any]:
    tile["last_run"] = norm_time(tile["last_run"])
    for flag in tile["flags"]:
        flag["seen_at"] = norm_time(flag.get("seen_at"))
    if tile["present"]:
        open_flags = len(tile["flags"])
        tile["state"] = "needs_you" if open_flags else ("warning" if tile["warnings"] else "ok")
    tile["files"] = sorted(set(tile["files"]))[:200]
    return tile


# --------------------------------------------------------------------------- cde-json


def collect_cde(ws: Workspace) -> dict[str, Any]:
    out_rel = ws.output_rel("cde", "cde_out")
    tile = _tile("cde-json", ws, out_rel, role="CDE registers and ISO 19650 lifecycle")
    out_dir = ws.path(out_rel)
    projects = sorted(out_dir.glob("*.cde.json")) if out_dir.is_dir() else []
    if not projects:
        return _finish(tile)

    status = Counter()
    suitability = Counter()
    phases = Counter()
    event_types = Counter()
    weeks = Counter()
    containers = revisions = links = 0
    mail_links: set[str] = set()
    container_ids: list[str] = []
    stamps: list[str | None] = []
    event_ids: set[str] = set()

    for path in projects:
        data = read_json(path, markers=('"cde.project',))
        if not isinstance(data, dict) or not has_shape(data, CDE_SHAPE):
            tile["warnings"].append(f"{ws.rel(path)} could not be read")
            continue
        tile["present"] = True
        tile["files"].append(ws.rel(path))
        stamps.append(data.get("generated_at"))
        for c in data.get("containers") or []:
            if not isinstance(c, dict):
                continue
            containers += 1
            container_ids.append(str(c.get("container_id", "")))
            status[str(c.get("current_status") or "unknown")] += 1
            suitability[str(c.get("current_suitability") or "-")] += 1
            phases[str(c.get("current_phase") or "-")] += 1
            revisions += len(c.get("revisions") or [])
        for link in data.get("semantic_links") or []:
            if not isinstance(link, dict):
                continue
            links += 1
            if link.get("provenance") == "haparchida-outlook-markdown":
                target = str(link.get("target_id", ""))
                mail_links.add(target.split("#", 1)[0])
        for ev in data.get("events") or []:
            if isinstance(ev, dict):
                event_ids.add(str(ev.get("event_id")))
                event_types[str(ev.get("event_type") or "unknown")] += 1
                wk = iso_week(ev.get("timestamp", ""))
                if wk:
                    weeks[wk] += 1
        for disc in data.get("discrepancies") or []:
            if not isinstance(disc, dict) or disc.get("resolution_status", "open") != "open":
                continue
            field_name = str(disc.get("field_name", "value"))
            cid = str(disc.get("container_id", ""))
            tile["flags"].append(
                {
                    "kind": "cde_discrepancy",
                    "discrepancy_type": str(disc.get("type") or ""),
                    "tool": "cde-json",
                    "source": ws.rel(path),
                    "key": str(disc.get("discrepancy_id") or f"{cid}:{field_name}"),
                    "severity": str(disc.get("severity", "warning")),
                    "title": f"{cid}: {field_name} differs between sources",
                    "text": f"Which {field_name} is right for {cid}? {disc.get('note', '')}".strip(),
                    "values": [
                        {"label": "CDE register", "value": str(disc.get("cde_value", "")), "source": "cde register"},
                        {
                            "label": "Other source",
                            "value": str(disc.get("other_value", "")),
                            "source": str(disc.get("other_source", "")),
                        },
                    ],
                    "options": [],
                    "seen_at": data.get("generated_at"),
                    "subject": cid,
                }
            )

    history = out_dir / "_history" / "events.jsonl"
    if history.is_file():
        tile["files"].append(ws.rel(history))
        for ev in read_jsonl(history):
            if str(ev.get("event_id")) in event_ids:
                continue
            event_ids.add(str(ev.get("event_id")))
            event_types[str(ev.get("event_type") or "unknown")] += 1
            wk = iso_week(ev.get("timestamp", ""))
            if wk:
                weeks[wk] += 1

    tile["last_run"] = _max_iso(stamps) or iso_mtime(projects[-1])
    tile["counts"] = {
        "projects": len(projects),
        "containers": containers,
        "revisions": revisions,
        "events": len(event_ids),
        "links": links,
        "open_discrepancies": len(tile["flags"]),
    }
    tile["charts"] = {
        "status": _counter_rows(status),
        "suitability": _counter_rows(suitability),
        "phases": _counter_rows(phases, sort_by_key=True),
        "event_types": _counter_rows(event_types),
        "events_per_week": _counter_rows(_fill_periods(weeks, "week"), sort_by_key=True),
    }
    tile["_mail_links"] = sorted(mail_links)
    tile["_container_ids"] = sorted(set(filter(None, container_ids)))
    return _finish(tile)


# --------------------------------------------------------------------------- ifc-json


def collect_ifc(ws: Workspace) -> dict[str, Any]:
    out_rel = ws.output_rel("ifc", "ifc_out")
    tile = _tile("ifc-json", ws, out_rel, role="IFC models, round-trip audit")
    out_dir = ws.path(out_rel)
    if not out_dir.is_dir():
        return _finish(tile)
    # One folder per model (ifc_out/<model>/), or a single model directly in ifc_out/.
    folders = [out_dir] + sorted(
        p for p in out_dir.iterdir()
        if p.is_dir() and ((p / "00_manifest.json").is_file() or any(p.glob("*.roundtrip_audit.json")))
    )
    manifests = [f / "00_manifest.json" for f in folders if (f / "00_manifest.json").is_file()]
    audits = sorted(a for f in folders for a in f.glob("*.roundtrip_audit.json"))
    diffs = sorted(d for f in folders for d in f.glob("*.comparison_diff.json"))
    if not manifests and not audits:
        return _finish(tile)
    tile["present"] = True

    verdicts = Counter()
    categories = Counter()
    severities = Counter()
    models: list[dict[str, Any]] = []
    stamps: list[str | None] = []
    schemas: set[str] = set()
    entities = 0
    read_manifests = 0

    for manifest in manifests:
        m = read_json(manifest, markers=('"haparchida-ifc-manifest"',))
        if not isinstance(m, dict) or not has_shape(m, IFC_SHAPE):
            tile["warnings"].append(f"{ws.rel(manifest)} could not be read")
            continue
        read_manifests += 1
        tile["files"].append(ws.rel(manifest))
        src = m.get("source") or {}
        if src.get("schema"):
            schemas.add(str(src["schema"]))
        stamps.append(iso_mtime(manifest))
        model_name = str(src.get("filename") or manifest.parent.name)
        dup = (m.get("audit") or {}).get("duplicate_property_sets") or {}
        disjoint_only: list[tuple[str, int]] = []
        for name in sorted(dup):
            info = dup[name] if isinstance(dup[name], dict) else {"elements": dup[name]}
            count = int(info.get("elements") or 0)
            differing = int(info.get("differing_elements") or 0)
            disjoint = int(info.get("disjoint_elements") or 0)
            if differing == 0 and disjoint > 0:
                disjoint_only.append((name, count))
                continue
            tile["flags"].append(
                {
                    "kind": "ifc_duplicate_pset",
                    "tool": "ifc-json",
                    "source": ws.rel(manifest),
                    "key": f"duplicate_pset:{name}",
                    "severity": "warning",
                    "title": f"{model_name}: {count} element(s) carry more than one property set named {name!r}",
                    "text": (
                        f"Can the property sets named {name!r} be merged? They are kept apart "
                        f"(as '{name} #<GlobalId>'). In {differing} element(s) the same property has different "
                        f"values; in {disjoint} element(s) the copies share no property. "
                        "Copies can come from other versions or other authoring dates, so check before merging."
                    ),
                    "values": [
                        {"label": "Elements", "value": str(count), "source": model_name},
                        {"label": "Same property, different values", "value": str(differing), "source": model_name},
                        {"label": "Copies share no property", "value": str(disjoint), "source": model_name},
                    ],
                    "options": [
                        {"value": "mergeable", "label": "Same meaning: they may be merged"},
                        {"value": "keep_apart", "label": "Keep them apart"},
                    ],
                    "seen_at": iso_mtime(manifest),
                    "subject": f"{model_name}: {name}",
                }
            )
        if disjoint_only:
            names = ", ".join(n for n, _c in disjoint_only)
            total_els = sum(c for _n, c in disjoint_only)
            tile["warnings"].append(
                f"{model_name}: {len(disjoint_only)} property set name(s) split across disjoint copies "
                f"({names}; {total_els} element hits, 0 conflicting values; kept apart as '<Name> #<GlobalId>')"
            )

    for path in audits:
        a = read_json(path, markers=('"haparchida-ifc-roundtrip-audit"',))
        if not isinstance(a, dict):
            tile["warnings"].append(f"{ws.rel(path)} could not be read")
            continue
        tile["files"].append(ws.rel(path))
        stamps.append(iso_mtime(path))
        verdict = str(a.get("verdict", "unknown"))
        verdicts[verdict] += 1
        summary = a.get("summary") or {}
        entities += int(summary.get("original_semantic_entities") or 0)
        models.append(
            {
                "label": path.name.replace(".roundtrip_audit.json", ""),
                "verdict": verdict,
                "entity_match_rate": summary.get("entity_match_rate"),
                "attribute_match_rate": summary.get("attribute_match_rate"),
                "property_match_rate": summary.get("property_match_rate"),
            }
        )
        for err in a.get("errors") or []:
            if not isinstance(err, dict):
                continue
            sev = str(err.get("severity", "warning"))
            severities[sev] += 1
            categories[str(err.get("category", "other"))] += 1
            if sev not in {"error", "warning"}:
                continue
            ref = f"{err.get('ifc_class', '')} {err.get('global_id') or ''}".strip()
            tile["flags"].append(
                {
                    "kind": "ifc_roundtrip_error",
                    "values_are_choices": False,
                    "tool": "ifc-json",
                    "source": ws.rel(path),
                    "key": f"{err.get('error_id')}:{err.get('global_id')}:{err.get('field_path')}",
                    "severity": sev,
                    "title": f"Round-trip difference in {ref}: {err.get('field_path', '')}",
                    "text": (
                        f"Is this IFC round-trip difference acceptable? {err.get('diagnosis', '')}"
                    ).strip(),
                    "values": [
                        {"label": "Original IFC", "value": _short(err.get("original_value")), "source": "original IFC"},
                        {
                            "label": "Reconstructed",
                            "value": _short(err.get("reconstructed_value")),
                            "source": "reconstructed IFC",
                        },
                    ],
                    "options": [
                        {"value": "accept_known_loss", "label": "Accept as a known loss"},
                        {"value": "converter_issue", "label": "Report as a converter issue"},
                    ],
                    "seen_at": iso_mtime(path),
                    "subject": ref,
                }
            )

    for path in diffs:
        d = read_json(path, markers=('"haparchida-ifc-comparison-diff"',))
        if not isinstance(d, dict):
            continue
        tile["files"].append(ws.rel(path))
        for diff in d.get("diffs") or []:
            if not isinstance(diff, dict) or diff.get("severity") not in {"error", "warning"}:
                continue
            ref = f"{diff.get('ifc_class', '')} {diff.get('global_id') or ''}".strip()
            tile["flags"].append(
                {
                    "kind": "ifc_view_difference",
                    "tool": "ifc-json",
                    "source": ws.rel(path),
                    "key": f"{diff.get('diff_id')}:{diff.get('global_id')}:{diff.get('field_path')}",
                    "severity": str(diff.get("severity")),
                    "title": f"Views disagree on {ref}: {diff.get('field_path', '')}",
                    "text": f"Which value is right? {diff.get('note', '')}".strip(),
                    "values": [
                        {"label": "Compact JSON", "value": _short(diff.get("compact_value")), "source": "compact"},
                        {
                            "label": "Strict ifcJSON",
                            "value": _short(diff.get("strict_ifcjson_value")),
                            "source": "strict ifcJSON",
                        },
                    ],
                    "options": [],
                    "seen_at": iso_mtime(path),
                    "subject": ref,
                }
            )

    tile["last_run"] = _max_iso(stamps)
    tile["counts"] = {
        "models": max(len(audits), read_manifests),
        "entities": entities,
        "roundtrip_errors": sum(severities.values()),
        "schema": ", ".join(sorted(schemas)) or "-",
    }
    tile["charts"] = {
        "verdicts": _counter_rows(verdicts),
        "error_categories": _counter_rows(categories),
        "error_severity": _counter_rows(severities),
        "models": models,
    }
    return _finish(tile)


def _short(value: Any, limit: int = 160) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    return text if len(text) <= limit else text[: limit - 1] + "…"


# --------------------------------------------------------------------------- vectorpdf-json


def collect_vectorpdf(ws: Workspace) -> dict[str, Any]:
    out_rel = ws.output_rel("vectorpdf", "vectorpdf_out")
    hist_rel = ws.output_rel("vectorpdf_history", "vectorpdf_history")
    tile = _tile("vectorpdf-json", ws, out_rel, role="Vector PDF drawings, title blocks, revisions")
    out_dir = ws.path(out_rel)
    drawings = sorted(out_dir.glob("*.json")) if out_dir.is_dir() else []
    audit = Counter()
    plans: set[str] = set()
    stamps: list[str | None] = []
    confidence: list[dict[str, Any]] = []
    count = 0

    for path in drawings:
        d = read_json(path, markers=('"vectorpdf.drawing',))
        if not isinstance(d, dict) or not str(d.get("schema", "")).startswith("vectorpdf.drawing"):
            continue
        if not has_shape(d, DRAWING_SHAPE):
            tile["present"] = True
            tile["warnings"].append(f"{ws.rel(path)} could not be read")
            continue
        count += 1
        tile["present"] = True
        tile["files"].append(ws.rel(path))
        stamps.append(d.get("ingested_at"))
        plan = str(d.get("logical_plan_candidate") or path.stem)
        plans.add(plan)
        qa = d.get("quality_audit") or {}
        status = str(qa.get("audit_status", "unknown"))
        audit[status] += 1
        conf = (qa.get("confidence_scores") or {}).get("title_block_confidence")
        if isinstance(conf, (int, float)):
            confidence.append({"label": path.stem, "value": round(float(conf), 3)})

        meta = d.get("observed_metadata") or {}
        file_revs = [str(r) for r in (meta.get("filename_candidates") or {}).get("revision_candidates") or []]
        pages = d.get("pages") or []
        block = (pages[0].get("plankopf") or {}).get("fields", {}) if pages and isinstance(pages[0], dict) else {}
        block_rev = str(block.get("revision") or "")
        if file_revs and block_rev and block_rev not in file_revs:
            tile["flags"].append(
                {
                    "kind": "vectorpdf_revision_mismatch",
                    "tool": "vectorpdf-json",
                    "source": ws.rel(path),
                    "key": f"{plan}:revision",
                    "severity": "warning",
                    "title": f"{plan}: file name and title block give different revisions",
                    "text": f"Which revision is the file {d.get('source_filename', path.name)}?",
                    "values": [
                        {"label": "File name", "value": ", ".join(file_revs), "source": "file name"},
                        {"label": "Title block", "value": block_rev, "source": "title block"},
                    ],
                    "options": [],
                    "seen_at": d.get("ingested_at"),
                    "subject": plan,
                }
            )
        if status not in {"verified", "unknown"}:
            warnings = [str(w) for w in qa.get("warnings") or []]
            tile["flags"].append(
                {
                    "kind": "vectorpdf_needs_review",
                    "values_are_choices": False,
                    "tool": "vectorpdf-json",
                    "source": ws.rel(path),
                    "key": f"{d.get('doc_id') or path.stem}:audit",
                    "severity": "info",
                    "title": f"{path.stem}: extraction needs a review ({status})",
                    "text": "Accept this drawing's extracted title block and text as correct?"
                    + (f" Warnings: {'; '.join(warnings)}" if warnings else ""),
                    "values": [
                        {
                            "label": "Title block",
                            "value": ", ".join(f"{k}={v}" for k, v in sorted(block.items()) if k != "scales"),
                            "source": "title block",
                        }
                    ],
                    "options": [
                        {"value": "accept", "label": "Accept as extracted"},
                        {"value": "rerun", "label": "Re-run the conversion"},
                    ],
                    "seen_at": d.get("ingested_at"),
                    "subject": plan,
                }
            )

    revisions_per_plan = Counter()
    hist = ws.path(hist_rel) / "revisions.jsonl"
    if hist.is_file():
        tile["files"].append(ws.rel(hist))
        for row in read_jsonl(hist):
            revisions_per_plan[str(row.get("logical_plan_candidate") or "unknown")] += 1
            stamps.append(row.get("ingested_at"))

    tile["last_run"] = _max_iso(stamps)
    tile["counts"] = {"drawings": count, "plans": len(plans), "history_entries": sum(revisions_per_plan.values())}
    tile["charts"] = {
        "audit_status": _counter_rows(audit),
        "revisions_per_plan": _counter_rows(revisions_per_plan),
        "title_block_confidence": confidence,
    }
    return _finish(tile)


# --------------------------------------------------------------------------- pdf-markdown


def _page_numbers(items: Any) -> list[int]:
    """Page numbers from a pdf-markdown page list. The JSON record writes `{page, reason}`
    objects (`document.not_converted_pages`), the conversion summary plain integers."""
    pages: list[int] = []
    for item in items or []:
        value = item.get("page") if isinstance(item, dict) else item
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number not in pages:
            pages.append(number)
    return pages


def collect_pdf_markdown(ws: Workspace) -> dict[str, Any]:
    out_rel = ws.output_rel("pdf_markdown", "pdf_markdown_out")
    tile = _tile("pdf-markdown", ws, out_rel, role="Reports and specifications to Markdown")
    out_dir = ws.path(out_rel)
    catalog = out_dir / "_library" / "catalog.jsonl"
    if not catalog.is_file():
        return _finish(tile)
    tile["present"] = True
    tile["files"].append(ws.rel(catalog))
    page_types = Counter()
    coverage = Counter()
    docs = pages = 0
    stamps: list[str | None] = [iso_mtime(catalog)]

    for entry in read_jsonl(catalog):
        docs += 1
        pages += int(entry.get("pages") or 0)
        for k, v in (entry.get("page_types") or {}).items():
            page_types[str(k)] += int(v or 0)
        rec_rel = entry.get("record")
        if not isinstance(rec_rel, str) or not rec_rel:
            continue
        try:
            rec_path = resolve_inside(out_dir.resolve(), rec_rel)
        except ValueError:
            continue
        rec = read_json(rec_path, markers=('"pdf_markdown.document',))
        if not isinstance(rec, dict) or not has_shape(rec, RECORD_SHAPE):
            tile["warnings"].append(f"{ws.rel(rec_path)} could not be read")
            continue
        tile["files"].append(ws.rel(rec_path))
        stamps.append(iso_mtime(rec_path))
        slug = str(entry.get("slug") or rec.get("slug") or rec_path.stem)
        not_converted = _page_numbers((rec.get("document") or {}).get("not_converted_pages"))
        low_cov: list[int] = []
        for page in rec.get("pages") or []:
            if not isinstance(page, dict):
                continue
            ok = page.get("coverage_ok")
            coverage["ok" if ok is not False else "low"] += 1
            if ok is False:
                low_cov.append(int(page.get("page") or 0))
            if page.get("status") not in (None, "converted") and int(page.get("page") or 0) not in not_converted:
                not_converted.append(int(page.get("page") or 0))
        if not_converted:
            tile["flags"].append(
                {
                    "kind": "pdf_pages_not_converted",
                    "values_are_choices": False,
                    "tool": "pdf-markdown",
                    "source": ws.rel(rec_path),
                    "key": f"{slug}:not_converted:{','.join(map(str, sorted(not_converted)))}",
                    "severity": "warning",
                    "title": f"{slug}: {len(not_converted)} page(s) not converted",
                    "text": f"Pages {', '.join(map(str, sorted(not_converted)))} of {slug} were not converted. "
                    "Accept the gap or convert again (for example with OCR)?",
                    "values": [{"label": "Pages", "value": ", ".join(map(str, sorted(not_converted))), "source": "record"}],
                    "options": [
                        {"value": "accept_gap", "label": "Accept the gap"},
                        {"value": "rerun_ocr", "label": "Convert again with OCR"},
                    ],
                    "seen_at": rec.get("updated"),
                    "subject": slug,
                }
            )
        if low_cov:
            tile["flags"].append(
                {
                    "kind": "pdf_low_coverage",
                    "values_are_choices": False,
                    "tool": "pdf-markdown",
                    "source": ws.rel(rec_path),
                    "key": f"{slug}:low_coverage:{','.join(map(str, sorted(low_cov)))}",
                    "severity": "info",
                    "title": f"{slug}: low text coverage on {len(low_cov)} page(s)",
                    "text": f"Pages {', '.join(map(str, sorted(low_cov)))} of {slug} have low text coverage. Accept them?",
                    "values": [{"label": "Pages", "value": ", ".join(map(str, sorted(low_cov))), "source": "record"}],
                    "options": [
                        {"value": "accept", "label": "Accept"},
                        {"value": "rerun_ocr", "label": "Convert again with OCR"},
                    ],
                    "seen_at": rec.get("updated"),
                    "subject": slug,
                }
            )

    tile["last_run"] = _max_iso(stamps)
    tile["counts"] = {"documents": docs, "pages": pages, "low_coverage_pages": coverage.get("low", 0)}
    tile["charts"] = {"page_types": _counter_rows(page_types), "coverage": _counter_rows(coverage)}
    return _finish(tile)


# --------------------------------------------------------------------------- outlook-markdown


def collect_outlook(ws: Workspace, cde_tile: dict[str, Any] | None = None) -> dict[str, Any]:
    out_rel = ws.output_rel("outlook_markdown", "raw/mail")
    tile = _tile("outlook-markdown", ws, out_rel, role="E-mail notes (exported by you)")
    tile["manual"] = True
    out_dir = ws.path(out_rel)
    notes = sorted(out_dir.glob("*.md")) if out_dir.is_dir() else []
    if not notes:
        return _finish(tile)
    tile["present"] = True
    linked = set((cde_tile or {}).get("_mail_links") or [])
    containers = list((cde_tile or {}).get("_container_ids") or [])
    cde_present = bool(cde_tile and cde_tile.get("present"))
    months = Counter()
    linked_count = 0
    stamps: list[str | None] = []

    for path in notes:
        fm = read_frontmatter(path)
        rel = ws.rel(path)
        tile["files"].append(rel)
        date = str(fm.get("date") or "")
        if re.match(r"^\d{4}-\d{2}", date):
            months[date[:7]] += 1
            stamps.append(date)
        if rel in linked:
            linked_count += 1
            continue
        if not cde_present:
            continue
        attachments = fm.get("attachments") or []
        if not isinstance(attachments, list):
            attachments = [attachments]
        names = [_SIZE_SUFFIX_RE.sub("", str(a)).strip() for a in attachments if str(a).strip()]
        options = [{"value": cid, "label": cid} for cid in containers[:12]]
        options.append({"value": "not_project_related", "label": "Not related to a container"})
        tile["flags"].append(
            {
                "kind": "mail_unlinked",
                    "values_are_choices": False,
                "tool": "outlook-markdown",
                "source": rel,
                "key": rel,
                "severity": "info",
                "title": f"E-mail note not linked: {str(fm.get('subject') or path.stem)[:80]}",
                "text": "Which container does this e-mail note belong to?",
                "values": [
                    {"label": "Subject", "value": str(fm.get("subject") or ""), "source": "front matter"},
                    {"label": "Attachments", "value": ", ".join(names) or "(none)", "source": "front matter"},
                ],
                "options": options,
                "seen_at": date or iso_mtime(path),
                "subject": str(fm.get("thread") or ""),
            }
        )

    tile["last_run"] = _max_iso(stamps) or iso_mtime(notes[-1])
    tile["counts"] = {"notes": len(notes), "linked": linked_count, "unlinked": len(notes) - linked_count}
    tile["charts"] = {"notes_per_month": _counter_rows(_fill_periods(months, "month"), sort_by_key=True)}
    return _finish(tile)


# --------------------------------------------------------------------------- series


def collect_dms_ecm(ws: Workspace) -> dict[str, Any]:
    tile = _tile("dms_ecm-json", ws, "-", role="Document management and ECM exports")
    tile["state"] = "in_development"
    return tile


def collect_series(ws: Workspace) -> list[dict[str, Any]]:
    """Run every collector in a fixed order. Internal helper keys (`_…`) are dropped."""
    cde = collect_cde(ws)
    tiles = [
        cde,
        collect_ifc(ws),
        collect_vectorpdf(ws),
        collect_pdf_markdown(ws),
        collect_outlook(ws, cde),
        collect_dms_ecm(ws),
    ]
    for tile in tiles:
        for key in [k for k in tile if k.startswith("_")]:
            del tile[key]
    return tiles
