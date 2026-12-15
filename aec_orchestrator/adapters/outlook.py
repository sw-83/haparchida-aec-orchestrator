# SPDX-License-Identifier: Apache-2.0
"""outlook-markdown adapter: one file card per e-mail note that names a container.

Only container IDs go into the card: from attachment file names (medium) and from
the subject line (low, so it links but never creates a conflict). The subject,
the people and the body stay out of the card.
"""

from __future__ import annotations

import re
from typing import Any

from ..contract import card_check
from ..monitor.collect import _SIZE_SUFFIX_RE, read_frontmatter
from . import claim, file_time, make_card, pointer

SCHEMA = "outlook_markdown.note/1"
_ISO_IN_TEXT = re.compile(r"(?<![A-Z0-9-])([A-Z0-9]+(?:-[A-Z0-9]+){6})(?![A-Z0-9-])")


def build(ws: Any) -> list[tuple[dict[str, Any], str]]:
    folder = ws.path(ws.output_rel("outlook_markdown", "raw/mail"))
    if not folder.is_dir():
        return []
    cards = []
    for path in sorted(folder.glob("*.md")):
        fm = read_frontmatter(path)
        if not fm:
            continue
        found: dict[str, dict[str, Any]] = {}
        attachment_subjects: list[dict[str, Any]] = []
        attachments = fm.get("attachments") or []
        if not isinstance(attachments, list):
            attachments = [attachments]
        for a, att in enumerate(attachments):
            name = _SIZE_SUFFIX_RE.sub("", str(att)).strip()
            if not name:
                continue
            cid, _rev = card_check.container_from_filename(name)
            if card_check.parse_iso19650(cid):
                key = card_check.container_key(cid)
                found.setdefault(key, claim("container_id", key, name, method="adapter.outlook:attachments",
                                            evidence=pointer("front_matter", "attachments", a), confidence="medium",
                                            origin="derived"))
            else:
                attachment_subjects.append({
                    "ref": f"attachment:{a}",
                    "type": "container",
                    "claims": [claim("x.outlook.attachment_filename", name, name,
                                     method="adapter.outlook:attachment_filename",
                                     evidence=pointer("front_matter", "attachments", a),
                                     confidence="medium", origin="observed")],
                })
        for match in _ISO_IN_TEXT.finditer(str(fm.get("subject") or "").upper()):
            key = card_check.container_key(match.group(1))
            if card_check.parse_iso19650(key):
                found.setdefault(key, claim("container_id", key, None, method="adapter.outlook:subject",
                                            evidence=pointer("front_matter", "subject"), confidence="low",
                                            origin="derived"))
        if not found and not attachment_subjects:
            continue
        subjects = [{"ref": f"container:{cid}", "type": "container", "claims": [c]} for cid, c in sorted(found.items())] + attachment_subjects
        stat = path.stat()
        cards.append(
            (
                make_card(
                    schema=SCHEMA,
                    generated_at=file_time(path),
                    kind="file",
                    filename=path.name,
                    sha256=card_check.sha256_file(path),
                    size_bytes=stat.st_size,
                    media_type="text/markdown",
                    native_path=ws.rel(path),
                    subjects=subjects,
                ),
                ws.rel(path),
            )
        )
    return cards
