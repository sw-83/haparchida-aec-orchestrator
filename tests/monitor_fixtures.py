# SPDX-License-Identifier: Apache-2.0
"""A small synthetic project workspace with the files each converter writes (shapes as in their 0.x releases)."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

from aec_orchestrator.agent_tools import load_default_settings

GR = "PRJ01-ARC-B1-01-GR-0101"
DT = "PRJ01-ARC-B1-01-DT-0404"


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")


def _jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def drawing(name: str, plan: str, file_rev: str, block_rev: str, status: str, audit: str = "verified") -> dict:
    return {
        "schema": "vectorpdf.drawing/1",
        "doc_id": name[:12],
        "sha256": hashlib.sha256(name.encode()).hexdigest(),
        "ingested_at": "2026-12-01T10:00:00+00:00",
        "source_filename": name + ".pdf",
        "logical_plan_candidate": plan,
        "observed_metadata": {"filename_candidates": {"revision_candidates": [file_rev]}},
        "quality_audit": {
            "audit_status": audit,
            "warnings": [] if audit == "verified" else ["title block partly outlined"],
            "confidence_scores": {"title_block_confidence": 0.85},
        },
        "pages": [{"plankopf": {"fields": {"plan_id": plan, "revision": block_rev, "status": status}}}],
    }


def make_workspace(root: Path, *, mail_subject: str = "Fire safety concept C01") -> Path:
    """Write the synthetic workspace into `root` and return it."""
    settings = load_default_settings()
    _write(root / "_orchestrator" / "agent_settings.json", settings)

    cde = {
        "schema": "cde.project/1",
        "project_id": "PRJ01",
        "generated_at": "2026-12-01T12:00:00Z",
        "containers": [
            {"container_id": GR, "current_status": "Published", "current_suitability": "A1", "current_phase": "LP5", "revisions": [{}, {}]},
            {"container_id": DT, "current_status": "WIP", "current_suitability": "S0", "current_phase": "LP5", "revisions": [{}]},
        ],
        "events": [
            {"event_id": "ev_1", "event_type": "container_created", "timestamp": "2026-10-29T00:00:00Z"},
            {"event_id": "ev_2", "event_type": "approved", "timestamp": "2026-11-18T00:00:00Z"},
        ],
        "semantic_links": [
            {"provenance": "haparchida-outlook-markdown", "relation": "LINKS_ARTIFACT", "source_id": GR, "target_id": "raw/mail/linked.md"},
        ],
        "discrepancies": [
            {
                "discrepancy_id": "disc_1",
                "container_id": GR,
                "field_name": "status",
                "cde_value": "Published (revision C)",
                "other_value": "Shared (Shared S3)",
                "other_source": "haparchida-vectorpdf-json:vectorpdf_out/GR_RevC.json",
                "note": "inspect before release.",
                "resolution_status": "open",
                "severity": "warning",
            },
            {"discrepancy_id": "disc_2", "container_id": DT, "field_name": "status", "resolution_status": "resolved"},
        ],
    }
    _write(root / "cde_out" / "prj01.cde.json", cde)
    _jsonl(
        root / "cde_out" / "_history" / "events.jsonl",
        [
            {"event_id": "ev_2", "event_type": "approved", "timestamp": "2026-11-18T00:00:00Z"},
            {"event_id": "ev_3", "event_type": "status_changed", "timestamp": "2026-12-01T00:00:00Z"},
        ],
    )

    _write(root / "ifc_out" / "00_manifest.json", {"format": "haparchida-ifc-manifest", "source": {"schema": "IFC4"}})
    _write(
        root / "ifc_out" / "model.roundtrip_audit.json",
        {
            "format": "haparchida-ifc-roundtrip-audit",
            "verdict": "NEEDS_CONVERTER_REVIEW",
            "summary": {"original_semantic_entities": 12, "entity_match_rate": 1.0},
            "errors": [
                {
                    "error_id": "RT-0001",
                    "severity": "error",
                    "category": "property",
                    "ifc_class": "IfcWall",
                    "global_id": "2O2Fr$t4X7Zf8NOew3FLOH",
                    "field_path": "Pset_WallCommon.FireRating",
                    "original_value": "F90",
                    "reconstructed_value": None,
                    "diagnosis": "property lost on reconstruction",
                }
            ],
        },
    )
    _write(root / "ifc_out" / "model.comparison_diff.json", {"format": "haparchida-ifc-comparison-diff", "diffs": []})

    _write(root / "vectorpdf_out" / "GR_RevC.json", drawing("GR_RevC", GR, "C", "C", "Shared S3"))
    _write(root / "vectorpdf_out" / "GR_IndexC.json", drawing("GR_IndexC", GR, "C", "B", "Shared S2", audit="needs_llm_review"))
    _write(root / "vectorpdf_out" / "DT_RevA.json", drawing("DT_RevA", DT, "A", "A", "WIP S0"))
    _write(root / "vectorpdf_out" / "not_a_drawing.json", {"schema": "something/else"})
    _jsonl(
        root / "vectorpdf_history" / "revisions.jsonl",
        [
            {"logical_plan_candidate": GR, "ingested_at": "2026-11-01T00:00:00+00:00"},
            {"logical_plan_candidate": GR, "ingested_at": "2026-12-01T10:00:00+00:00"},
            {"logical_plan_candidate": DT, "ingested_at": "2026-12-01T10:00:00+00:00"},
        ],
    )

    slug = "PRJ01-FIR-B1-XX-RP-F-0001_C01"
    _jsonl(
        root / "pdf_markdown_out" / "_library" / "catalog.jsonl",
        [{"slug": slug, "pages": 3, "page_types": {"text": 2, "scan": 1}, "record": f"{slug}/{slug}.json"}],
    )
    _write(
        root / "pdf_markdown_out" / slug / f"{slug}.json",
        {
            "schema": "pdf_markdown.document/1",
            "slug": slug,
            "updated": "2026-12-01",
            # the shapes pdf-markdown writes: `{page, reason}` objects, page status "not converted"
            "document": {"not_converted_pages": [{"page": 3, "reason": "scanned page, OCR off"}]},
            "pages": [
                {"page": 1, "status": "converted", "coverage_ok": True},
                {"page": 2, "status": "converted", "coverage_ok": False},
                {"page": 3, "status": "not converted", "reason": "scanned page, OCR off", "coverage_ok": None},
            ],
        },
    )

    _write(
        root / "raw" / "mail" / "linked.md",
        '---\nsubject: "Fire safety concept C01"\ndate: "2026-03-01"\nthread: "[[Fire safety concept]]"\n'
        'attachments: ["PRJ01-FIR-B1-XX-RP-F-0001_C01.pdf (120 KB)"]\n---\n\nbody\n',
    )
    _write(
        root / "raw" / "mail" / "unlinked.md",
        "\ufeff---\nsubject: " + json.dumps(mail_subject) + '\ndate: "2026-01-15"\nattachments: ["Minutes.pdf (12 KB)"]\n---\n\nbody\n',
    )
    return root


class TempWorkspace:
    """Context manager: a fresh synthetic workspace in a temporary folder."""

    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs

    def __enter__(self) -> Path:
        self._tmp = Path(tempfile.mkdtemp(prefix="hap_ws_")).resolve()
        return make_workspace(self._tmp / "PRJ01", **self.kwargs)

    def __exit__(self, *exc) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)


STUB_CONVERTER = """\
import pathlib, sys
args = sys.argv[1:]
out = pathlib.Path(args[args.index("--output") + 1])
out.mkdir(parents=True, exist_ok=True)
(out / "stub_ran.txt").write_text(" ".join(args), encoding="utf-8")
print("stub converter wrote", out, "from", pathlib.Path.cwd())
"""


def stub_command(folder: Path) -> str:
    """A command line for the stub converter, usable as an HAPARCHIDA_*_CMD override."""
    script = folder / "stub_converter.py"
    script.write_text(STUB_CONVERTER, encoding="utf-8")
    import shlex

    return f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}"
