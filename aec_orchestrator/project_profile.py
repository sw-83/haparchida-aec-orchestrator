# SPDX-License-Identifier: Apache-2.0
"""Configurable European Project Profile (`_orchestrator/project_profile.json`).

Centralizes project-level ISO 19650 role-code pack, phase-gate preset, storey numbering
convention, area measurement standard, vertical datum, custom container-ID grammar,
and non-PII pseudonymization salt. Standard library only.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .contract import card_check

PROFILE_SCHEMA = "haparchida.project_profile/1"
PROFILE_FILE = "project_profile.json"

DEFAULT_PROFILE: dict[str, Any] = {
    "schema": PROFILE_SCHEMA,
    "national_annex": "generic",
    "phase_template": "iso19650_gates",
    "storey_numbering_convention": "european",
    "ground_level_code": "00",
    "area_standard": "iso_9836",
    "vertical_datum": "evrf2019",
    "container_id_regex": None,
    "role_overrides": {},
    "provenance_salt": None,  # no public default: without a project salt, cards carry no actor hash
}


def load_project_profile(workspace_root: Path | None) -> dict[str, Any]:
    """Load `_orchestrator/project_profile.json` merged with defaults and legacy `agent_settings.json` overrides."""
    profile = dict(DEFAULT_PROFILE)
    profile["role_overrides"] = {}
    if workspace_root is None:
        return profile
    orch = Path(workspace_root) / "_orchestrator"

    # Legacy fallback: read `iso19650` block from `_orchestrator/agent_settings.json` first
    settings_path = orch / "agent_settings.json"
    if settings_path.is_file():
        try:
            settings = json.loads(settings_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            settings = None  # the monitor reports unreadable settings
        iso = settings.get("iso19650") if isinstance(settings, dict) else None
        if isinstance(iso, dict):
            if isinstance(iso.get("role_table"), str) and iso["role_table"]:
                profile["national_annex"] = iso["role_table"]
            if isinstance(iso.get("role_overrides"), dict):
                profile["role_overrides"] = dict(iso["role_overrides"])

    # Explicit `_orchestrator/project_profile.json` takes precedence
    prof_path = orch / PROFILE_FILE
    if prof_path.is_file():
        where = f"_orchestrator/{PROFILE_FILE}"
        try:
            raw = json.loads(prof_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"{where} cannot be read: {type(exc).__name__}: {exc}".replace(str(workspace_root), ".")) from None
        if not isinstance(raw, dict):
            raise ValueError(f"{where} must hold a JSON object")
        # Support legacy benchmark alias keys if canonical keys are omitted
        for alias, canonical in (
            ("phase_framework", "phase_template"),
            ("level_convention", "storey_numbering_convention"),
        ):
            if canonical not in raw and alias in raw and raw[alias] is not None:
                profile[canonical] = raw[alias]
        for key in (
            "national_annex",
            "phase_template",
            "storey_numbering_convention",
            "ground_level_code",
            "area_standard",
            "vertical_datum",
            "container_id_regex",
            "provenance_salt",
        ):
            if key in raw and raw[key] is not None:
                profile[key] = raw[key]
        if isinstance(raw.get("role_overrides"), dict):
            profile["role_overrides"] = {**profile["role_overrides"], **raw["role_overrides"]}
        if profile["container_id_regex"] is not None:
            try:
                re.compile(profile["container_id_regex"])
            except (re.error, TypeError) as exc:
                raise ValueError(f"{where}: container_id_regex is not a valid pattern: {exc}") from None

    return profile


def validate_project_profile(profile: dict[str, Any]) -> list[str]:
    """Validate a project profile against the canonical vocabulary."""
    errors: list[str] = []
    vocab = card_check.vocab()
    annex = profile.get("national_annex", "generic")
    if annex not in vocab["role_code_tables"]:
        errors.append(f"unknown national_annex: {annex!r}")
    conv = profile.get("storey_numbering_convention", "european")
    if conv not in ("european", "us"):
        errors.append(f"invalid storey_numbering_convention: {conv!r}")
    area_std = profile.get("area_standard", "iso_9836")
    if area_std not in vocab["area_standard"]["enum"]:
        errors.append(f"unknown area_standard: {area_std!r}")
    vdatum = profile.get("vertical_datum", "evrf2019")
    if vdatum not in vocab["vertical_datum"]["enum"]:
        errors.append(f"unknown vertical_datum: {vdatum!r}")
    return errors
