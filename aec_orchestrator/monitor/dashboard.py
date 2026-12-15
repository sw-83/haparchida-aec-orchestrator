# SPDX-License-Identifier: Apache-2.0
"""Render the one dashboard template in its two modes.

- **File mode** (`monitor --html`): the snapshot is embedded; the page is
  read-only and shows the `decide` command for each answer.
- **App mode** (MCP Apps, `ui://haparchida/dashboard.html`): no data is
  embedded; the host sends the `show_dashboard` tool result to the page, and a
  confirmed click calls the app-only tool `dashboard_record_decision`.

The page loads nothing from the network.
"""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

PLACEHOLDER = "/*__HAPARCHIDA_DATA__*/"
APP_RESOURCE_URI = "ui://haparchida/dashboard.html"


def template() -> str:
    return resources.files(__package__).joinpath("dashboard.html").read_text(encoding="utf-8")


def _embed(data: Any) -> str:
    text = json.dumps(data, ensure_ascii=False, sort_keys=True)
    # Keep the JSON inert inside <script type="application/json">.
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def render_file(snapshot: dict[str, Any]) -> str:
    return template().replace(PLACEHOLDER, _embed(snapshot), 1)


def render_app() -> str:
    return template().replace(PLACEHOLDER, "null", 1)
