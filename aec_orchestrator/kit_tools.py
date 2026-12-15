# SPDX-License-Identifier: Apache-2.0
"""Maintain the card contract kit and its byte-identical copies in the converter repositories."""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .contract import card_check

CANONICAL_KIT = Path(card_check.__file__).resolve().parent
PIN_RE = re.compile(r'^EXPECTED_KIT_SHA256\s*=\s*["\']([0-9a-f]{64})["\']', re.MULTILINE)


def write_manifest(kit_dir: Path = CANONICAL_KIT) -> str:
    """Rewrite KIT.sha256 for the canonical kit. Returns the new kit hash."""
    (kit_dir / card_check.KIT_MANIFEST).write_text(card_check.compute_kit_manifest(kit_dir), encoding="utf-8")
    return card_check.kit_hash(kit_dir)


def export_kit(target: Path, source: Path = CANONICAL_KIT) -> list[str]:
    """Copy the kit into `target` (a folder named 'contract'). Returns the copied relative paths."""
    target = Path(target)
    if target.name != "contract":
        raise ValueError(f"refusing to export into {target}: the target folder must be named 'contract'")
    problems = card_check.verify_kit(source)
    if problems:
        raise ValueError("canonical kit does not match its KIT.sha256: " + "; ".join(problems))
    copied = []
    for rel in card_check.kit_file_list(source) + [card_check.KIT_MANIFEST]:
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / rel, dst)
        copied.append(rel)
    return copied


@dataclass
class KitReport:
    kit_dir: Path
    problems: list[str] = field(default_factory=list)
    pin_file: Path | None = None
    pin_value: str | None = None

    @property
    def ok(self) -> bool:
        return not self.problems


def read_pin(pin_file: Path) -> str | None:
    m = PIN_RE.search(pin_file.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def find_repo_kits(repo: Path) -> list[Path]:
    """Kit folders in a repository: <repo>/<package>/contract/ that hold a KIT.sha256."""
    return sorted(p.parent for p in Path(repo).glob(f"*/contract/{card_check.KIT_MANIFEST}"))


def check_kit_copy(kit_dir: Path, canonical: Path = CANONICAL_KIT) -> KitReport:
    """Compare one kit copy with the canonical kit, byte for byte, and check the package pin."""
    report = KitReport(kit_dir=kit_dir)
    report.problems += [f"copy: {p}" for p in card_check.verify_kit(kit_dir)]
    canonical_files = set(card_check.kit_file_list(canonical)) | {card_check.KIT_MANIFEST}
    copy_files = set(card_check.kit_file_list(kit_dir)) | (
        {card_check.KIT_MANIFEST} if (kit_dir / card_check.KIT_MANIFEST).is_file() else set()
    )
    for rel in sorted(canonical_files - copy_files):
        report.problems.append(f"missing in copy: {rel}")
    for rel in sorted(copy_files - canonical_files):
        report.problems.append(f"not in canonical kit: {rel}")
    for rel in sorted(canonical_files & copy_files):
        if (kit_dir / rel).read_bytes() != (canonical / rel).read_bytes():
            report.problems.append(f"differs from canonical: {rel}")
    pin_file = kit_dir.parent / "contract_pin.py"
    canonical_hash = card_check.kit_hash(canonical)
    if pin_file.is_file():
        report.pin_file = pin_file
        report.pin_value = read_pin(pin_file)
        if report.pin_value != canonical_hash:
            report.problems.append(f"contract_pin.py pins {report.pin_value} but the canonical kit is {canonical_hash}")
    else:
        report.problems.append("missing contract_pin.py next to the contract folder")
    return report
